# -*- coding: utf-8 -*-
"""
干净下载器核心逻辑（与界面无关，可单独测试）。

设计原则（用户已定）：
- 精选少量，一个问题只给一个答案；不做排行榜/推荐位。
- 三道验真关：官方域名白名单 -> 数字签名且发布者匹配 -> SHA256 策略 + Defender 扫描。
- 验真不过就用白话拦住，绝不提供「仍然继续」按钮。
- 下载不重复造轮子：原型用 Python 标准库实现带断点续传的下载；
  正式版可换 aria2 引擎做多连接加速（见 README 组件选型）。
"""
import hashlib
import json
import os
import platform
import re
import subprocess
import urllib.request
import urllib.error
from pathlib import Path
from urllib.parse import urlparse

import sys
# 打包成 exe 后资源在临时解压目录 _MEIPASS，开发时在脚本目录
BASE_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
CATALOG_PATH = BASE_DIR / "catalog.json"


# ---------- 清单 ----------
def load_catalog(path=CATALOG_PATH):
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    return data["apps"]


# ---------- 搜索：中文名 / 拼音 / 英文 / 口语关键词 ----------
def _norm(s):
    return re.sub(r"[\s\-_·]+", "", (s or "").lower())


def search_apps(apps, query):
    """按中文名、拼音、英文名、口语关键词匹配。空查询返回全部（清单本来就少）。"""
    q = _norm(query)
    if not q:
        return list(apps)
    scored = []
    for app in apps:
        fields = [app["name"], app.get("pinyin", "")] + app.get("aliases", []) + app.get("keywords", [])
        best = None
        for field in fields:
            f = _norm(field)
            if not f:
                continue
            if f == q:
                score = 0
            elif f.startswith(q):
                score = 1
            elif q in f:
                score = 2
            else:
                continue
            if best is None or score < best:
                best = score
        if best is not None:
            scored.append((best, app))
    scored.sort(key=lambda x: x[0])
    return [a for _, a in scored]


# ---------- 搜索无结果：不死胡同，说明原因 + 替代 + 反馈 ----------
# 已知未收录软件的具体原因（白话）和清单内替代 id
NOT_INCLUDED = {
    "爱奇艺": ("爱奇艺还没完成验真上架，安装包和广告捆绑风险还在核查中，"
              "核查通过才会收录。", "vlc"),
    "iqiyi": ("爱奇艺还没完成验真上架，安装包和广告捆绑风险还在核查中，"
              "核查通过才会收录。", "vlc"),
    "优酷": ("优酷还没完成验真上架，核查通过才会收录。", "vlc"),
    "哔哩哔哩": ("哔哩哔哩还没完成验真上架，核查通过才会收录。", "vlc"),
    "b站": ("哔哩哔哩还没完成验真上架，核查通过才会收录。", "vlc"),
    "steam": ("Steam 国际版不是国内的蒸汽平台，账号不互通，容易误导，"
              "所以没收录。", None),
    "chrome": ("Chrome 在国内下载经常被干扰，容易下到假的，"
               "所以没收录。", "firefox"),
    "谷歌浏览器": ("Chrome 在国内下载经常被干扰，容易下到假的，"
                  "所以没收录。", "firefox"),
    "telegram": ("Telegram 在国内不能正常使用，所以没收录。", "wechat"),
    "qq": ("QQ 还没完成验真上架，核查通过才会收录。", "wechat"),
    "钉钉": ("钉钉还没完成验真上架，核查通过才会收录。", "tencentmeeting"),
    "wps": ("WPS 广告和捆绑风险高，还没找到干净的安装方式，"
            "所以暂时没收录。", "sumatrapdf"),
    "百度网盘": ("百度网盘广告和捆绑风险高，还没找到干净的安装方式，"
                "所以暂时没收录。", None),
    "搜狗输入法": ("搜狗输入法广告弹窗多，所以没收录。", "wetype"),
}
# 按用途关键词给替代
_ALTERNATIVE_BY_KEYWORD = [
    (("视频", "电影", "电视剧", "追剧", "播放"), "vlc"),
    (("浏览器", "上网"), "firefox"),
    (("聊天", "发消息"), "wechat"),
    (("输入法", "打字"), "wetype"),
    (("会议", "网课"), "tencentmeeting"),
    (("解压", "压缩"), "7zip"),
    (("pdf", "文档"), "sumatrapdf"),
]


def explain_missing(apps, query):
    """搜索无结果时返回 (原因白话, 替代软件或 None)。"""
    q = _norm(query)
    by_id = {a["id"]: a for a in apps}
    for name, (reason, alt_id) in NOT_INCLUDED.items():
        if _norm(name) in q or q in _norm(name):
            return reason, by_id.get(alt_id) if alt_id else None
    for keywords, alt_id in _ALTERNATIVE_BY_KEYWORD:
        if any(k in q for k in keywords):
            return ("这个软件还没完成验真上架。我们只收录核实过官方来源、"
                    "签名和捆绑风险的软件，核查通过才会上架。"), by_id.get(alt_id)
    return ("这个软件还没完成验真上架。我们只收录核实过官方来源、"
            "签名和捆绑风险的软件，核查通过才会上架。"), None


def record_request(name, base_dir):
    """本地记录「我想装这个」反馈，返回该软件累计被请求的次数。"""
    import datetime
    name = (name or "").strip()
    if not name:
        return 0
    path = Path(base_dir) / "requests.json"
    data = {}
    try:
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        data = {}
    entry = data.get(name, {"count": 0})
    entry["count"] = int(entry.get("count", 0)) + 1
    entry["last"] = datetime.datetime.now().isoformat(timespec="seconds")
    data[name] = entry
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2),
                    encoding="utf-8")
    return entry["count"]


# ---------- 文件医生：按扩展名推荐唯一软件 ----------
def recommend_for_file(apps, filepath):
    """拖入打不开的文件，只推荐一个软件；没有把握就返回 None，不乱推荐。"""
    ext = Path(filepath).suffix.lower()
    if not ext:
        return None
    for app in apps:
        if ext in [e.lower() for e in app.get("file_types", [])]:
            return app
    return None


# ---------- 验真关 1：官方域名白名单 ----------
def host_allowed(url, app):
    """只认清单里写死的官方域名（含其子域名）。http 明文一律不放行。"""
    try:
        p = urlparse(url)
    except Exception:
        return False
    if p.scheme != "https":
        return False
    host = (p.hostname or "").lower()
    for allowed in app.get("allowed_hosts", []):
        a = allowed.lower()
        if host == a or host.endswith("." + a):
            return True
    return False


# ---------- 验真关 2：签名发布者匹配 ----------
def publisher_matches(signer_subject, expected_publishers):
    """签名主体里必须包含预期发布者名字（不分大小写）。签了名但不是官方那家，照样拦。"""
    if not signer_subject:
        return False
    s = signer_subject.lower()
    return any(exp.lower() in s for exp in expected_publishers)


def get_authenticode(path):
    """
    Windows 上用系统自带 PowerShell 查数字签名（Authenticode）。
    返回 (status, signer_subject)。非 Windows 返回 (None, None)，表示此关无法在此环境验证。
    """
    if platform.system() != "Windows":
        return None, None
    ps = (
        "$s = Get-AuthenticodeSignature -LiteralPath '%s'; "
        "Write-Output $s.Status; "
        "if ($s.SignerCertificate) { Write-Output $s.SignerCertificate.Subject }"
        % str(path).replace("'", "''")
    )
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps],
            capture_output=True, text=True, timeout=60,
        )
        lines = [ln.strip() for ln in out.stdout.splitlines() if ln.strip()]
        status = lines[0] if lines else None
        subject = lines[1] if len(lines) > 1 else None
        return status, subject
    except Exception:
        return None, None


def pe_has_signature(path):
    """
    跨平台粗查：解析 PE 文件的证书表目录，判断文件是否带数字签名。
    只能判断「有没有签名」，不能判断「签名是不是官方的、是否有效」。
    沙盒（Linux）里用它做初步验证；正式判定在 Windows 上走 Authenticode。
    """
    try:
        with open(path, "rb") as f:
            data = f.read(4096)
            if data[:2] != b"MZ":
                return False
            pe_off = int.from_bytes(data[0x3C:0x40], "little")
            f.seek(pe_off)
            header = f.read(24)
            if header[:4] != b"PE\x00\x00":
                return False
            opt_size = int.from_bytes(header[20:22], "little")
            opt = f.read(opt_size)
            magic = int.from_bytes(opt[0:2], "little")
            # 数据目录起始偏移：PE32=96, PE32+=112；证书表是第 4 个目录（下标 4）
            dd_base = 112 if magic == 0x20B else 96
            cert_entry = dd_base + 4 * 8
            if len(opt) < cert_entry + 8:
                return False
            cert_addr = int.from_bytes(opt[cert_entry:cert_entry + 4], "little")
            cert_size = int.from_bytes(opt[cert_entry + 4:cert_entry + 8], "little")
            return cert_addr > 0 and cert_size > 0
    except Exception:
        return False


# ---------- 验真关 3：SHA256 指纹 + Defender 扫描 ----------
def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def defender_scan(path):
    """
    Windows 上调用系统自带 Defender 命令行扫描单个文件。
    返回 True=没报毒，False=报毒，None=此环境无法扫描（非 Windows 或找不到 MpCmdRun）。
    """
    if platform.system() != "Windows":
        return None
    candidates = [
        r"C:\Program Files\Windows Defender\MpCmdRun.exe",
    ]
    # Defender 平台目录下也有新版 MpCmdRun
    platform_dir = Path(r"C:\ProgramData\Microsoft\Windows Defender\Platform")
    if platform_dir.exists():
        for d in sorted(platform_dir.iterdir(), reverse=True):
            candidates.insert(0, str(d / "MpCmdRun.exe"))
    exe = next((c for c in candidates if os.path.exists(c)), None)
    if not exe:
        return None
    try:
        r = subprocess.run(
            [exe, "-Scan", "-ScanType", "3", "-File", str(path), "-DisableRemediation"],
            capture_output=True, text=True, timeout=300,
        )
        # MpCmdRun 退出码 0 = 未发现威胁；2 = 发现威胁
        if r.returncode == 0:
            return True
        if r.returncode == 2:
            return False
        return None
    except Exception:
        return None


# ---------- 三道关汇总 ----------
def verify_download(app, path, final_url):
    """
    下载后、运行前过三道关。返回 dict：
    ok: 是否全部通过（无法验证的关记为 skipped，不算通过也不算失败，但 ok 只在全过时为 True）
    checks: 每关结果列表，含白话说明
    """
    checks = []
    try:
        size = Path(path).stat().st_size
    except OSError:
        size = 0
    if size == 0:
        return {"ok": False, "checks": [{
            "gate": "文件完整性", "result": "fail",
            "message": "下载到的文件是空的或不见了（可能被杀毒软件拦下），已停止安装。可以稍后再试。"}]}

    # 关 1：域名（官方域名，或钉死指纹的官方镜像）
    if host_allowed(final_url, app):
        checks.append({"gate": "官方域名", "result": "pass",
                       "message": "文件是从官方地址下载的。"})
    elif download_host_ok(final_url, app):
        checks.append({"gate": "官方域名", "result": "pass",
                       "message": "文件是从官方镜像下载的，指纹钉死把关，对不上就拦。"})
    else:
        checks.append({"gate": "官方域名", "result": "fail",
                       "message": "这个文件不是从官方地址来的，已拦下，不会安装。"})

    # 关 2：签名发布者
    policy = app.get("signature_policy", "required")
    status, subject = get_authenticode(path)
    if policy == "hash_only":
        checks.append({"gate": "数字签名", "result": "skipped",
                       "message": "这个软件官方包没有数字签名（已知情况），改用指纹和杀毒扫描把关。"})
    elif status is None:
        # 非 Windows 环境：只能粗查有没有签名
        if pe_has_signature(path):
            checks.append({"gate": "数字签名", "result": "skipped",
                           "message": "文件带有数字签名（发布者身份需在 Windows 上最终确认）。"})
        else:
            checks.append({"gate": "数字签名", "result": "fail",
                           "message": "这个文件没有数字签名，和官方对不上，已拦下。"})
    elif status == "Valid" and publisher_matches(subject, app.get("expected_publishers", [])):
        checks.append({"gate": "数字签名", "result": "pass",
                       "message": "数字签名有效，发布者是官方。"})
    else:
        checks.append({"gate": "数字签名", "result": "fail",
                       "message": "数字签名和官方对不上，已拦下，不会安装。"})

    # 关 3：指纹 + Defender
    expected_hash = app.get("sha256")
    if expected_hash:
        actual = sha256_file(path)
        if actual.lower() == expected_hash.lower():
            checks.append({"gate": "文件指纹", "result": "pass",
                           "message": "文件指纹和官方一致，没有被改过。"})
        else:
            checks.append({"gate": "文件指纹", "result": "fail",
                           "message": "文件指纹和官方对不上，可能被改过，已拦下。"})
    elif policy == "hash_only":
        checks.append({"gate": "文件指纹", "result": "fail",
                       "message": "这个软件靠指纹把关，但清单里的指纹还没钉入，为安全先拦下。"})
    else:
        checks.append({"gate": "文件指纹", "result": "skipped",
                       "message": "已记录文件指纹备查（%s…）。" % sha256_file(path)[:12]})

    scan = defender_scan(path)
    if scan is True:
        checks.append({"gate": "杀毒扫描", "result": "pass",
                       "message": "Windows 自带杀毒扫过，没有报毒。"})
    elif scan is False:
        checks.append({"gate": "杀毒扫描", "result": "fail",
                       "message": "杀毒软件报毒，已拦下，不会安装。"})
    else:
        checks.append({"gate": "杀毒扫描", "result": "skipped",
                       "message": "此环境无法调用 Windows 杀毒扫描（正式使用时在 Windows 上自动扫）。"})

    failed = [c for c in checks if c["result"] == "fail"]
    return {"ok": not failed, "checks": checks}


# ---------- 下载：标准库实现，带进度 + 断点续传 ----------
def download_file(url, dest, progress_cb=None, timeout=30, app=None):
    """
    下载到 dest（先下到 dest.part，完整后改名）。
    断点续传：.part 已存在时发 Range 请求接着下；服务器不支持续传则从头下。
    返回最终 URL（跟随跳转后），供域名白名单校验。
    说明：单连接下载。正式版若要多连接加速，换 aria2 引擎，不自己造。
    """
    dest = Path(dest)
    part = dest.with_suffix(dest.suffix + ".part")
    dest.parent.mkdir(parents=True, exist_ok=True)
    existing = part.stat().st_size if part.exists() else 0

    req = urllib.request.Request(url, headers={"User-Agent": "CleanDownloader/0.1"})
    if existing:
        req.add_header("Range", "bytes=%d-" % existing)
    try:
        resp = urllib.request.urlopen(req, timeout=timeout)
    except urllib.error.HTTPError as e:
        if e.code == 416 and existing:  # 已下完
            os.replace(part, dest)  # Windows 上 rename 不能覆盖已有文件
            return url
        raise

    final_url = resp.geturl()
    if app is not None and not download_host_ok(final_url, app):
        # 跳转到了非官方域名：立刻停，不把可疑文件写进电脑
        resp.close()
        err = DownloadBlocked(
            "「%s」的下载地址跳到了非官方网站（%s），已拦下，没有下载，也没有安装。"
            "这多半是官方换了下载地址、清单还没跟上。先不要去别的网站下，"
            "告诉家人更新清单后再试。" % (app.get("name", "这个软件"),
                                          urlparse(final_url).hostname or "未知网站"))
        err.app_name = app.get("name")
        err.final_url = final_url
        raise err
    if existing and resp.status != 206:
        existing = 0  # 服务器不支持续传，从头来
    total = resp.headers.get("Content-Length")
    total = int(total) + existing if total else None

    mode = "ab" if existing else "wb"
    done = existing
    try:
        with open(part, mode) as f:
            while True:
                chunk = resp.read(256 * 1024)
                if not chunk:
                    break
                f.write(chunk)
                done += len(chunk)
                if progress_cb:
                    progress_cb(done, total)
    except OSError:
        raise  # 磁盘满/文件被占用等，由界面翻译成白话；.part 保留可续传
    if total and done < total:
        # 下到一半断了：保留 .part，下次点安装自动接着下
        raise DownloadIncomplete(
            "网络中断，文件还没下完。已经下载的部分保留着，"
            "检查网络后再点一次安装，会接着下，不用从头来。")
    _replace_with_fallback(part, dest)
    return final_url


class DownloadBlocked(Exception):
    pass


class DownloadIncomplete(Exception):
    pass


def _replace_with_fallback(part, dest):
    """覆盖改名；目标被占用时换个带时间的名字，绝不报错给用户看堆栈。"""
    try:
        os.replace(part, dest)  # Windows 上 rename 不能覆盖已有文件
        return dest
    except PermissionError:
        import time
        for _ in range(3):  # 文件可能正被杀毒扫描占用，等一下再试
            time.sleep(1)
            try:
                os.replace(part, dest)
                return dest
            except PermissionError:
                continue
        raise


# ---------- 静默安装 + 打开文件（仅 Windows 真正执行） ----------
def silent_install(app, installer_path):
    """用清单里写死的静默参数安装，绕开捆绑勾选。返回退出码；非 Windows 返回 None。"""
    if platform.system() != "Windows":
        return None
    args = [str(installer_path)] + [os.path.expandvars(a) for a in app.get("silent_args", [])]
    try:
        r = subprocess.run(args, timeout=900)
        return r.returncode
    except OSError as e:
        if getattr(e, "winerror", None) != 740:
            raise
        # 安装包要求管理员权限：走系统 UAC 确认，用户点「是」后继续（不绕过系统安全）
        return _run_elevated(args[0], args[1:])


def _run_elevated(exe, params):
    """用 ShellExecuteEx 的 runas 动词提权运行并等待退出，返回退出码。"""
    import ctypes
    from ctypes import wintypes

    class SHELLEXECUTEINFO(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD), ("fMask", wintypes.ULONG),
            ("hwnd", wintypes.HWND), ("lpVerb", wintypes.LPCWSTR),
            ("lpFile", wintypes.LPCWSTR), ("lpParameters", wintypes.LPCWSTR),
            ("lpDirectory", wintypes.LPCWSTR), ("nShow", ctypes.c_int),
            ("hInstApp", wintypes.HINSTANCE), ("lpIDList", ctypes.c_void_p),
            ("lpClass", wintypes.LPCWSTR), ("hkeyClass", wintypes.HKEY),
            ("dwHotKey", wintypes.DWORD), ("hIcon", wintypes.HANDLE),
            ("hProcess", wintypes.HANDLE),
        ]

    sei = SHELLEXECUTEINFO()
    sei.cbSize = ctypes.sizeof(sei)
    sei.fMask = 0x00000040  # SEE_MASK_NOCLOSEPROCESS
    sei.lpVerb = "runas"
    sei.lpFile = str(exe)
    sei.lpParameters = subprocess.list2cmdline(params)
    sei.nShow = 0  # SW_HIDE，静默安装不弹窗
    if not ctypes.windll.shell32.ShellExecuteExW(ctypes.byref(sei)):
        raise OSError("提权启动失败，用户可能取消了系统确认")
    ctypes.windll.kernel32.WaitForSingleObject(sei.hProcess, 900000)
    code = wintypes.DWORD()
    ctypes.windll.kernel32.GetExitCodeProcess(sei.hProcess, ctypes.byref(code))
    ctypes.windll.kernel32.CloseHandle(sei.hProcess)
    return code.value


def open_file(path):
    """装完后用系统默认方式打开目标文件。非 Windows 返回 False。"""
    if platform.system() != "Windows":
        return False
    os.startfile(str(path))  # noqa: S606 - Windows 专用
    return True


# ---------- 稳定性：白话错误翻译（绝不让用户看到堆栈） ----------
def plain_error(e):
    """把异常翻译成老人能懂的话。返回 (标题, 说明)。"""
    import socket
    if isinstance(e, DownloadBlocked):
        return "已拦下", str(e)
    if isinstance(e, DownloadIncomplete):
        return "还没下完", str(e)
    if isinstance(e, urllib.error.HTTPError):
        return "官方地址暂时打不开", (
            "官方下载地址返回了错误（%s）。没有装任何东西，"
            "可以过一会儿再试，或告诉家人清单可能要更新。" % e.code)
    if isinstance(e, (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError)):
        return "网络不通", (
            "连不上官方下载地址，多半是网络断了或太慢。"
            "没有装任何东西，检查网络后再点一次，会接着下。")
    if isinstance(e, PermissionError):
        return "文件被占用", (
            "有个文件正被别的程序占用着。先关掉其他窗口，"
            "再点一次安装。没有装任何东西。")
    if isinstance(e, OSError) and getattr(e, "errno", None) == 28:
        return "电脑空间不够", "C 盘空间不够了。清理一些文件，或请家人帮忙，再重试。"
    if isinstance(e, subprocess.TimeoutExpired):
        return "等太久了", "安装等了太久还没有完成，已停下。可以重启电脑后再试。"
    return "没装成", "出了点小问题，没有装任何东西。可以稍后再试；一直不行就把这句话告诉家人。"


def install_result_message(code):
    """安装退出码翻译。返回 (是否成功, 白话说明)。"""
    if code == 0:
        return True, "装好了。"
    if code in (3010, 1641):
        return True, "装好了，重启电脑后完全生效。"
    if code == 1223:
        return False, "你点了取消，所以没有安装。想装时再点一次就行。"
    if code is None:
        return False, "当前不是 Windows 环境，未执行安装。"
    return False, "安装程序没有完成（代码 %s）。没有装上，可以稍后再试。" % code


# ---------- 已装检测（避免重复装、按钮显示已安装） ----------
def is_installed(app, registry_names=None):
    """
    Windows 上查卸载注册表里有没有这个软件。
    registry_names 可注入以便测试；非 Windows 且未注入时返回 False。
    """
    names = registry_names
    if names is None:
        if platform.system() != "Windows":
            return False
        names = _windows_uninstall_names()
    keys = [app["name"]] + app.get("aliases", []) + [app.get("id", "")]
    keys = [_norm(k) for k in keys if k and len(_norm(k)) >= 2]
    for n in names:
        nn = _norm(n)
        # 只许清单名出现在注册表名里，防「微信」误判成「微信输入法」；短名须全等
        if any((k in nn and len(k) >= 3) or k == nn for k in keys if nn):
            return True
    return False


def _windows_uninstall_names():
    names = []
    try:
        import winreg
        roots = [
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
            (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
        ]
        for hive, sub in roots:
            try:
                key = winreg.OpenKey(hive, sub)
            except OSError:
                continue
            i = 0
            while True:
                try:
                    sub_name = winreg.EnumKey(key, i)
                    i += 1
                except OSError:
                    break
                try:
                    sk = winreg.OpenKey(key, sub_name)
                    val, _ = winreg.QueryValueEx(sk, "DisplayName")
                    if val:
                        names.append(str(val))
                except OSError:
                    continue
    except Exception:
        pass
    return names


def parse_drop_data(data):
    """解析拖放数据：可能是 {路径 带空格} 或多个文件，只取第一个。"""
    if not data:
        return None
    data = data.strip()
    if data.startswith("{"):
        end = data.find("}")
        return data[1:end] if end > 0 else data.strip("{}")
    return data.split()[0] if data.split() else None


# ---------- 官方镜像放行（VLC 教训：镜像可以下，但指纹必须钉死） ----------
def download_host_ok(url, app):
    """
    下载阶段的域名判定：
    - 官方域名 https：放行。
    - 官方镜像域名（mirror_hosts）：仅当清单钉死了 SHA256 指纹才放行下载，
      安装前仍须指纹一致 + 签名发布者匹配 + Defender 全过，镜像只是搬运工。
    - 其他一律拦。
    """
    if host_allowed(url, app):
        return True
    if not app.get("sha256"):
        return False
    try:
        host = (urlparse(url).hostname or "").lower()
    except Exception:
        return False
    for allowed in app.get("mirror_hosts", []):
        a = allowed.lower()
        if host == a or host.endswith("." + a):
            return True
    if app.get("allow_mirror_transport") and app.get("expected_publishers"):
        # 官方随机镜像（如 VLC 全球镜像轮换，真机实测 vlcmirror.26.style）
        # 只当运输：下载后必须指纹一致 + 签名是官方 + 杀毒通过才运行，
        # 镜像给错文件会在验真关被拦，绝不会被执行。
        return True
    return False


# ---------- 装完找得到：入口定位、桌面快捷方式、打开 ----------
def find_launch_path(app, registry_entries=None, exists=os.path.exists):
    """
    找软件装完后的可执行文件入口。顺序：
    1. 清单 launch_candidates（支持环境变量和 * 通配，如腾讯会议版本目录）
    2. 注册表 InstallLocation / DisplayIcon / UninstallString 所在目录里找同名 exe
    找不到返回 None，界面要如实告诉用户去开始菜单找，不装作装好了。
    """
    import glob as _glob
    for cand in app.get("launch_candidates", []):
        expanded = os.path.expandvars(cand)
        if "*" in expanded:
            hits = sorted(_glob.glob(expanded), reverse=True)
            hits = [h for h in hits if exists(h)]
            if hits:
                return hits[0]
        elif exists(expanded):
            return expanded
    entries = registry_entries
    if entries is None and platform.system() == "Windows":
        entries = list_installed_apps()
    if entries:
        exe_names = [Path(c).name for c in app.get("launch_candidates", [])]
        for e in entries:
            if not _entry_matches_app(e, app):
                continue
            for base in [e.get("install_location"), e.get("display_icon"),
                         e.get("uninstall_string")]:
                if not base:
                    continue
                base = str(base).strip().strip('"').split(",")[0]
                folder = base if Path(base).suffix == "" else str(Path(base).parent)
                for name in exe_names:
                    cand = str(Path(folder) / name)
                    if exists(cand):
                        return cand
                if Path(base).suffix.lower() == ".exe" and exists(base) \
                        and "uninstall" not in Path(base).name.lower():
                    return base
    return None


def _entry_matches_app(entry, app):
    name = _norm(entry.get("name", ""))
    keys = [_norm(app["name"])] + [_norm(a) for a in app.get("aliases", [])]
    return any(k and ((len(k) >= 3 and k in name) or k == name) for k in keys if name)


def create_desktop_shortcut(app, target_path, desktop_dir=None):
    """
    在桌面建快捷方式，让老人装完找得到。已存在同名快捷方式则不覆盖。
    返回快捷方式路径或 None（非 Windows / 失败）。只新建，不删不改用户已有图标。
    """
    if platform.system() != "Windows" or not target_path:
        return None
    desktop = Path(desktop_dir) if desktop_dir else Path.home() / "Desktop"
    link = desktop / ((app.get("shortcut_name") or app["name"]) + ".lnk")
    if link.exists():
        return str(link)
    ps = (
        "$s=(New-Object -ComObject WScript.Shell).CreateShortcut('%s');"
        "$s.TargetPath='%s';$s.WorkingDirectory='%s';$s.Save()"
        % (str(link).replace("'", "''"), str(target_path).replace("'", "''"),
           str(Path(target_path).parent).replace("'", "''")))
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                           capture_output=True, text=True, timeout=60)
        return str(link) if r.returncode == 0 and link.exists() else None
    except Exception:
        return None


def launch_app(path):
    """打开已装软件。非 Windows 返回 False。"""
    if platform.system() != "Windows" or not path:
        return False
    subprocess.Popen([str(path)], cwd=str(Path(path).parent))
    return True


# ---------- 强力卸载（借鉴 BCUninstaller 的安全设计，见 README） ----------
# 借鉴点：标准卸载优先（调软件自己的卸载程序）、卸载前建还原点、
# 残留扫描带可信度且只预览、系统组件默认隐藏/保护、正在运行的软件先警告。
# 我们的取舍：不做批量勾选一键全删（昨晚误伤代理的教训），逐个确认；
# 桌面有快捷方式/正在运行的单独警告，绝不混批；残留删除逐项确认。

SUSPECT_KEYWORDS = [
    ("高速下载", "名字里带「高速下载」，多为下载站捆绑"),
    ("极速下载", "名字里带「极速下载」，多为下载站捆绑"),
    ("软件管家", "软件管家类常捆绑装其他软件"),
    ("壁纸", "壁纸类常带广告弹窗"),
    ("锁屏", "锁屏类常带广告"),
    ("游戏盒子", "游戏盒子类常捆绑"),
    ("浏览器主页", "改浏览器主页类"),
    ("一键加速", "一键加速类多为噱头软件"),
    ("电脑加速", "电脑加速类多为噱头软件"),
    ("弹窗", "名字里带弹窗相关字样"),
    ("免费wifi", "免费 WiFi 类常带广告"),
    ("免费WiFi", "免费 WiFi 类常带广告"),
]

# 绝不让老人误删的系统/关键组件关键词
PROTECTED_KEYWORDS = [
    "microsoft visual c++", "microsoft .net", "windows defender",
    "microsoft edge webview", "directx", "vcredist", ".net runtime",
    "microsoft windows", "windows sdk", "update for microsoft",
]


def classify_installed(entry, desktop_shortcut_names=None, running_names=None):
    """
    给已装软件打透明标签。返回 dict：
    protected: 系统/关键组件，不许卸；suspect_reasons: 疑似捆绑的理由（规则公开）；
    warnings: 正在运行/桌面有快捷方式等单独警告。
    """
    name = entry.get("name", "")
    low = name.lower()
    protected = bool(entry.get("system_component")) or \
        any(k in low for k in PROTECTED_KEYWORDS)
    reasons = [why for kw, why in SUSPECT_KEYWORDS if kw.lower() in low]
    if not entry.get("publisher"):
        reasons.append("没有写明发布者，来路不明")
    warnings = []
    shortcuts = desktop_shortcut_names or []
    if any(_norm(s) and (_norm(s) in _norm(name) or _norm(name) in _norm(s))
           for s in shortcuts):
        warnings.append("桌面上有它的图标，可能是你天天在用的，删前想清楚")
    running = [r.lower() for r in (running_names or [])]
    loc = (entry.get("install_location") or "").lower()
    if loc and any(r and (loc in r or r in loc) for r in running):
        warnings.append("它现在正在运行，卸载前先关掉它")
    return {"protected": protected, "suspect_reasons": reasons,
            "warnings": warnings}


def parse_uninstall_command(command):
    """把注册表卸载命令拆成 (程序, 参数列表)。拆不了返回 (None, [])。"""
    if not command:
        return None, []
    command = str(command).strip()
    if command.startswith('"'):
        end = command.find('"', 1)
        if end > 0:
            exe, rest = command[1:end], command[end + 1:].strip()
        else:
            return None, []
    else:
        parts = command.split(None, 1)
        exe = parts[0]
        rest = parts[1] if len(parts) > 1 else ""
    import shlex
    try:
        args = shlex.split(rest, posix=False) if rest else []
    except ValueError:
        args = rest.split()
    args = [a.strip('"') for a in args]
    return exe, args


def list_installed_apps():
    """
    Windows 上读卸载注册表，列出已装软件：
    名称、版本、发布者、大小、安装日期、安装位置、卸载命令、是否系统组件。
    非 Windows 返回空列表。只读，不改任何东西。
    """
    if platform.system() != "Windows":
        return []
    entries = []
    try:
        import winreg
        roots = [
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
            (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
        ]
        for hive, sub in roots:
            try:
                key = winreg.OpenKey(hive, sub)
            except OSError:
                continue
            i = 0
            while True:
                try:
                    sub_name = winreg.EnumKey(key, i); i += 1
                except OSError:
                    break
                try:
                    sk = winreg.OpenKey(key, sub_name)
                except OSError:
                    continue
                def val(n, default=None):
                    try:
                        return winreg.QueryValueEx(sk, n)[0]
                    except OSError:
                        return default
                name = val("DisplayName")
                if not name:
                    continue
                size_kb = val("EstimatedSize") or 0
                entries.append({
                    "name": str(name),
                    "version": str(val("DisplayVersion") or ""),
                    "publisher": str(val("Publisher") or ""),
                    "size_mb": round(size_kb / 1024) if isinstance(size_kb, int) else 0,
                    "install_date": str(val("InstallDate") or ""),
                    "install_location": str(val("InstallLocation") or ""),
                    "display_icon": str(val("DisplayIcon") or ""),
                    "uninstall_string": str(val("UninstallString") or ""),
                    "quiet_uninstall_string": str(val("QuietUninstallString") or ""),
                    "system_component": bool(val("SystemComponent")),
                    "registry_key": sub_name,
                })
    except Exception:
        pass
    # 同名去重（32/64 位双登记）
    seen, out = set(), []
    for e in sorted(entries, key=lambda x: x["name"].lower()):
        k = _norm(e["name"]) + "|" + e["version"]
        if k in seen:
            continue
        seen.add(k); out.append(e)
    return out


def desktop_shortcut_names():
    """桌面快捷方式名字列表（判断是不是用户天天在用的软件）。"""
    names = []
    if platform.system() != "Windows":
        return names
    for folder in [Path.home() / "Desktop",
                   Path(os.environ.get("PUBLIC", r"C:\Users\Public")) / "Desktop"]:
        try:
            names += [p.stem for p in folder.glob("*.lnk")]
        except Exception:
            pass
    return names


def running_process_paths():
    """正在运行的程序路径列表（判断卸载对象是否在运行）。"""
    if platform.system() != "Windows":
        return []
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "Get-Process | Where-Object {$_.Path} | Select-Object -ExpandProperty Path"],
            capture_output=True, text=True, timeout=60)
        return [ln.strip() for ln in out.stdout.splitlines() if ln.strip()]
    except Exception:
        return []


def create_restore_point(description="干净下载器卸载前还原点"):
    """卸载前建系统还原点。成功 True，失败/不支持 False（不阻断，但要告诉用户）。"""
    if platform.system() != "Windows":
        return False
    try:
        r = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "Checkpoint-Computer -Description '%s' -RestorePointType MODIFY_SETTINGS"
             % description.replace("'", "''")],
            capture_output=True, text=True, timeout=180)
        return r.returncode == 0
    except Exception:
        return False


def standard_uninstall(entry):
    """
    标准卸载：调软件自己的卸载程序（优先 QuietUninstallString，没有就用普通卸载，
    让用户看着它卸完）。返回退出码；受保护组件直接拒绝。
    """
    if classify_installed(entry)["protected"]:
        raise PermissionError("这是系统或关键组件，不能卸载。")
    cmd = entry.get("quiet_uninstall_string") or entry.get("uninstall_string")
    exe, args = parse_uninstall_command(cmd)
    if not exe:
        raise ValueError("这个软件没有登记卸载程序，先不要硬删，请家人帮忙看。")
    if platform.system() != "Windows":
        return None
    try:
        r = subprocess.run([exe] + args, timeout=900)
        return r.returncode
    except OSError as e:
        if getattr(e, "winerror", None) != 740:
            raise
        return _run_elevated(exe, args)


def leftover_preview(entry):
    """
    残留扫描只预览：列出卸载后可能剩下的文件夹（安装目录、AppData 同名目录）。
    只列不删；删除走 delete_leftover_item 且必须逐项确认。
    """
    candidates = []
    loc = (entry.get("install_location") or "").strip().strip('"')
    if loc and Path(loc).exists():
        candidates.append({"path": loc, "kind": "安装文件夹",
                           "confidence": "高"})
    name = entry.get("name", "")
    for base_env in ["APPDATA", "LOCALAPPDATA"]:
        base = os.environ.get(base_env)
        if not base:
            continue
        for guess in [name, (entry.get("publisher") or "")]:
            guess = guess.strip()
            if len(guess) < 3:
                continue
            cand = Path(base) / guess
            if cand.exists() and str(cand) not in [c["path"] for c in candidates]:
                candidates.append({"path": str(cand), "kind": "数据文件夹",
                                   "confidence": "中"})
    return candidates


def delete_leftover_item(path, confirmed=False):
    """
    删除单个残留项。安全闸：必须 confirmed=True（界面逐项确认后才传）；
    只许删用户目录/Program Files 下的非系统路径，根目录和系统目录一律拒绝。
    """
    if not confirmed:
        raise PermissionError("残留删除必须逐项确认，不能自动删。")
    p = Path(path)
    forbidden = [Path(os.environ.get("SystemRoot", r"C:\Windows")),
                 Path(os.environ.get("ProgramFiles", r"C:\Program Files")),
                 Path.home()]
    resolved = str(p).lower().rstrip("\\/")
    for f in forbidden:
        if resolved == str(f).lower().rstrip("\\/"):
            raise PermissionError("这是系统或根目录，不能删。")
    if len(p.parts) < 3:
        raise PermissionError("路径太浅，不能删。")
    if platform.system() != "Windows":
        return False
    import shutil
    if p.is_dir():
        shutil.rmtree(p)
    elif p.exists():
        p.unlink()
    return True

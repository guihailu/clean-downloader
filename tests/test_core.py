# -*- coding: utf-8 -*-
"""核心逻辑单元测试：搜索、文件推荐、域名白名单、发布者匹配、验真汇总。"""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import core  # noqa: E402

APPS = core.load_catalog()
BY_ID = {a["id"]: a for a in APPS}


class TestCatalog(unittest.TestCase):
    def test_catalog_size_and_fields(self):
        self.assertEqual(len(APPS), 8)
        for gone in ["telegram", "steam", "chrome", "notepadpp", "obs"]:
            self.assertNotIn(gone, BY_ID)  # 国内环境审计下架
        for kept in ["wechat", "tencentmeeting", "wetype", "vlc"]:
            self.assertIn(kept, BY_ID)
        for app in APPS:
            for field in ["id", "name", "pinyin", "download_url", "allowed_hosts",
                          "expected_publishers", "silent_args", "winget_id"]:
                self.assertIn(field, app, "%s 缺字段 %s" % (app["id"], field))
            self.assertTrue(app["download_url"].startswith("https://"),
                            "%s 下载地址必须是 https" % app["id"])


class TestSearch(unittest.TestCase):
    def test_chinese_name(self):
        self.assertEqual(core.search_apps(APPS, "微信")[0]["id"], "wechat")

    def test_pinyin(self):
        self.assertEqual(core.search_apps(APPS, "weixin")[0]["id"], "wechat")
        self.assertEqual(core.search_apps(APPS, "jieya")[0]["id"], "7zip")

    def test_english(self):
        self.assertEqual(core.search_apps(APPS, "steam"), [])  # Steam 国际版已按国内环境下架
        self.assertEqual(core.search_apps(APPS, "开会")[0]["id"], "tencentmeeting")
        self.assertEqual(core.search_apps(APPS, "打字")[0]["id"], "wetype")
        self.assertEqual(core.search_apps(APPS, "Firefox")[0]["id"], "firefox")

    def test_colloquial(self):
        # 老人说口语也要能搜到
        self.assertEqual(core.search_apps(APPS, "解压")[0]["id"], "7zip")
        self.assertEqual(core.search_apps(APPS, "pdf")[0]["id"], "sumatrapdf")
        self.assertEqual(core.search_apps(APPS, "看视频")[0]["id"], "vlc")

    def test_empty_returns_all(self):
        self.assertEqual(len(core.search_apps(APPS, "")), len(APPS))

    def test_unknown_returns_empty(self):
        self.assertEqual(core.search_apps(APPS, "不存在的软件xyz"), [])

    def test_tencent_video(self):
        self.assertEqual(core.search_apps(APPS, "腾讯视频")[0]["id"],
                         "tencentvideo")
        self.assertEqual(core.search_apps(APPS, "追剧")[0]["id"],
                         "tencentvideo")

    def test_explain_missing_not_dead_end(self):
        reason, alt = core.explain_missing(APPS, "爱奇艺")
        self.assertIn("验真", reason)
        self.assertEqual(alt["id"], "vlc")
        reason, alt = core.explain_missing(APPS, "steam")
        self.assertIn("蒸汽平台", reason)
        self.assertIsNone(alt)
        reason, alt = core.explain_missing(APPS, "某个没听过的软件")
        self.assertIn("验真", reason)

    def test_record_request(self):
        with tempfile.TemporaryDirectory() as td:
            self.assertEqual(core.record_request("爱奇艺", td), 1)
            self.assertEqual(core.record_request("爱奇艺", td), 2)
            self.assertEqual(core.record_request("", td), 0)


class TestRecommend(unittest.TestCase):
    def test_pdf(self):
        self.assertEqual(core.recommend_for_file(APPS, "C:/Users/x/合同.PDF")["id"],
                         "sumatrapdf")

    def test_archive(self):
        self.assertEqual(core.recommend_for_file(APPS, "照片.zip")["id"], "7zip")
        self.assertEqual(core.recommend_for_file(APPS, "资料.rar")["id"], "7zip")

    def test_video(self):
        self.assertEqual(core.recommend_for_file(APPS, "录像.mp4")["id"], "vlc")

    def test_unknown_ext_returns_none(self):
        self.assertIsNone(core.recommend_for_file(APPS, "奇怪.xyz123"))
        self.assertIsNone(core.recommend_for_file(APPS, "没有扩展名"))


class TestHostAllowed(unittest.TestCase):
    def test_official_host(self):
        self.assertTrue(core.host_allowed(
            "https://dldir1.qq.com/weixin/Windows/WeChatSetup.exe",
            BY_ID["wechat"]))

    def test_subdomain_of_allowed(self):
        self.assertTrue(core.host_allowed(
            "https://files.sumatrapdfreader.org/x.exe", BY_ID["sumatrapdf"]))

    def test_fake_host_blocked(self):
        # 山寨站：域名长得像但不是官方
        self.assertFalse(core.host_allowed(
            "https://wechat-download.example.com/WeChatSetup.exe", BY_ID["wechat"]))
        self.assertFalse(core.host_allowed(
            "https://dldir1.qq.com.evil.com/x.exe", BY_ID["wechat"]))

    def test_http_blocked(self):
        # 明文 http 一律不放行（VLC 镜像跳转的真实情况）
        self.assertFalse(core.host_allowed(
            "http://mirror.lchost.net/videolan/vlc.exe", BY_ID["vlc"]))

    def test_third_party_mirror_blocked(self):
        self.assertFalse(core.host_allowed(
            "https://mirror.example.net/vlc.exe", BY_ID["vlc"]))


class TestPublisher(unittest.TestCase):
    def test_match(self):
        self.assertTrue(core.publisher_matches(
            "CN=Valve Corporation, O=Valve Corporation, L=Bellevue", ["Valve"]))

    def test_personal_signer_blocked(self):
        # 签名有效但签的是个人名字，不是官方公司 -> 拦（动漫共和国案例）
        self.assertFalse(core.publisher_matches(
            "CN=黄小芹, L=巴中市, S=四川省, C=CN", ["Valve"]))

    def test_empty_blocked(self):
        self.assertFalse(core.publisher_matches(None, ["Valve"]))
        self.assertFalse(core.publisher_matches("", ["Valve"]))


class TestVerify(unittest.TestCase):
    def _tmp_file(self, content=b"MZ" + b"\x00" * 2048):
        f = tempfile.NamedTemporaryFile(delete=False, suffix=".exe")
        f.write(content)
        f.close()
        return f.name

    def test_fake_domain_fails(self):
        path = self._tmp_file()
        result = core.verify_download(
            BY_ID["wechat"], path, "https://evil.example.com/WeChatSetup.exe")
        self.assertFalse(result["ok"])

    def test_unsigned_file_fails_signature_gate(self):
        # 无签名的假安装包 + 官方域名 -> 签名关拦下
        path = self._tmp_file()
        result = core.verify_download(
            BY_ID["wechat"], path,
            "https://dldir1.qq.com/weixin/Windows/WeChatSetup.exe")
        self.assertFalse(result["ok"])
        gates = {c["gate"]: c["result"] for c in result["checks"]}
        self.assertEqual(gates["官方域名"], "pass")
        self.assertEqual(gates["数字签名"], "fail")

    def test_hash_only_without_pinned_hash_fails(self):
        # 7-Zip 靠指纹把关，指纹未钉入前必须拦下，不能放行
        path = self._tmp_file()
        result = core.verify_download(
            BY_ID["7zip"], path, "https://www.7-zip.org/a/7z2409-x64.exe")
        self.assertFalse(result["ok"])

    def test_sha256(self):
        path = self._tmp_file(b"hello")
        self.assertEqual(
            core.sha256_file(path),
            "2cf24dba5fb0a30e26e83b2ac5b9e29e1b161e5c1fa7425e73043362938b9824")


if __name__ == "__main__":
    unittest.main(verbosity=2)


class TestStability(unittest.TestCase):
    """2026-12-13 用户质疑报错多之后补的稳定性回归。"""

    def test_plain_error_network(self):
        import urllib.error
        title, msg = core.plain_error(urllib.error.URLError("timed out"))
        self.assertIn("网络", title)
        self.assertNotIn("Traceback", msg)

    def test_plain_error_http(self):
        import urllib.error
        title, _ = core.plain_error(urllib.error.HTTPError("u", 404, "nf", {}, None))
        self.assertIn("官方", title)

    def test_plain_error_permission_and_disk(self):
        self.assertIn("占用", core.plain_error(PermissionError())[0])
        e = OSError("no space"); e.errno = 28
        self.assertIn("空间", core.plain_error(e)[0])

    def test_install_result_codes(self):
        self.assertTrue(core.install_result_message(0)[0])
        self.assertTrue(core.install_result_message(3010)[0])
        ok, msg = core.install_result_message(1223)
        self.assertFalse(ok); self.assertIn("取消", msg)
        self.assertFalse(core.install_result_message(1603)[0])

    def test_is_installed_injected(self):
        self.assertTrue(core.is_installed(BY_ID["wechat"], ["微信", "QQ"]))
        self.assertFalse(core.is_installed(BY_ID["wechat"], ["QQ", "钉钉"]))

    def test_parse_drop_data(self):
        self.assertEqual(core.parse_drop_data("{C:/我的 文档/合同 文件.pdf}"),
                         "C:/我的 文档/合同 文件.pdf")
        self.assertEqual(core.parse_drop_data("C:/a.zip C:/b.zip"), "C:/a.zip")
        self.assertIsNone(core.parse_drop_data(""))

    def test_chinese_space_path_recommend(self):
        app = core.recommend_for_file(APPS, "C:/Users/妈妈/桌面 新建/照片 压缩包.ZIP")
        self.assertEqual(app["id"], "7zip")

    def test_verify_missing_file_plain(self):
        r = core.verify_download(BY_ID["wechat"], "/nonexistent/x.exe",
                                 "https://dldir1.qq.com/x.exe")
        self.assertFalse(r["ok"])
        self.assertIn("杀毒", r["checks"][0]["message"])

    def test_download_blocked_early_on_bad_host(self):
        # 跳转到非官方域名必须在写文件前拦下
        import io, unittest.mock as mock
        class FakeResp(io.BytesIO):
            status = 200
            headers = {"Content-Length": "4"}
            def geturl(self): return "https://evil.example.com/x.exe"
        with tempfile.TemporaryDirectory() as d:
            dest = Path(d) / "x.exe"
            with mock.patch("urllib.request.urlopen", return_value=FakeResp(b"data")):
                with self.assertRaises(core.DownloadBlocked):
                    core.download_file("https://dldir1.qq.com/x.exe",
                                       dest, app=BY_ID["wechat"])
            self.assertFalse(dest.exists())

    def test_download_incomplete_keeps_part(self):
        import io, unittest.mock as mock
        class FakeResp(io.BytesIO):
            status = 200
            headers = {"Content-Length": "100"}
            def geturl(self): return "https://dldir1.qq.com/x.exe"
        with tempfile.TemporaryDirectory() as d:
            dest = Path(d) / "x.exe"
            with mock.patch("urllib.request.urlopen", return_value=FakeResp(b"short")):
                with self.assertRaises(core.DownloadIncomplete):
                    core.download_file("https://dldir1.qq.com/x.exe",
                                       dest, app=BY_ID["wechat"])
            self.assertTrue((Path(d) / "x.exe.part").exists())  # 保留续传

    def test_download_overwrite_existing(self):
        # 拍摄中报错回归：目标文件已存在时覆盖不能报错
        import io, unittest.mock as mock
        class FakeResp(io.BytesIO):
            status = 200
            headers = {"Content-Length": "4"}
            def geturl(self): return "https://dldir1.qq.com/x.exe"
        with tempfile.TemporaryDirectory() as d:
            dest = Path(d) / "中文 名.exe"
            dest.write_bytes(b"old!")
            with mock.patch("urllib.request.urlopen", return_value=FakeResp(b"new!")):
                core.download_file("https://dldir1.qq.com/x.exe",
                                   dest, app=BY_ID["wechat"])
            self.assertEqual(dest.read_bytes(), b"new!")


class TestEntryAndUninstaller(unittest.TestCase):
    """入口机制 + 强力卸载安全设计（2026-12-13 用户反馈后补）。"""

    def test_every_app_has_launch_entry(self):
        for app in APPS:
            self.assertTrue(app.get("launch_candidates"), app["id"])
            self.assertTrue(app.get("shortcut_name"), app["id"])

    def test_vlc_mirror_only_with_pinned_hash(self):
        vlc = BY_ID["vlc"]
        self.assertTrue(vlc["sha256"])
        # 官方随机镜像只当运输（真机实测 vlcmirror.26.style），内容靠指纹+签名把关
        self.assertTrue(core.download_host_ok(
            "https://vlcmirror.26.style/vlc.exe", vlc))
        no_hash = dict(vlc); no_hash["sha256"] = None
        self.assertFalse(core.download_host_ok(
            "https://vlcmirror.26.style/vlc.exe", no_hash))
        self.assertFalse(core.download_host_ok(
            "https://evil.example.com/wechat.exe", BY_ID["wechat"]))

    def test_wetype_not_confused_with_wechat(self):
        self.assertFalse(core.is_installed(BY_ID["wetype"], ["微信"]))
        self.assertTrue(core.is_installed(BY_ID["wetype"], ["微信输入法"]))

    def test_blocked_message_names_app(self):
        import io, unittest.mock as mock
        class FakeResp(io.BytesIO):
            status = 200
            headers = {"Content-Length": "4"}
            def geturl(self): return "https://evil.example.com/x.exe"
        with tempfile.TemporaryDirectory() as d:
            with mock.patch("urllib.request.urlopen",
                            return_value=FakeResp(b"data")):
                with self.assertRaises(core.DownloadBlocked) as ctx:
                    core.download_file(BY_ID["wechat"]["download_url"],
                                       Path(d) / "x.exe", app=BY_ID["wechat"])
            self.assertIn("微信", str(ctx.exception))
            self.assertIn("清单", str(ctx.exception))

    def test_find_launch_path_candidates(self):
        app = {"name": "微信", "aliases": [],
               "launch_candidates": ["/nonexistent/WeChat.exe", "/tmp/WeChat.exe"]}
        self.assertEqual(
            core.find_launch_path(app, registry_entries=[],
                                  exists=lambda p: p == "/tmp/WeChat.exe"),
            "/tmp/WeChat.exe")
        self.assertIsNone(core.find_launch_path(
            app, registry_entries=[], exists=lambda p: False))

    def test_classify_protected_and_suspect(self):
        sys_e = {"name": "Microsoft Visual C++ 2015 Redistributable",
                 "publisher": "Microsoft", "system_component": False}
        self.assertTrue(core.classify_installed(sys_e)["protected"])
        bad = {"name": "XX高速下载器", "publisher": "", "system_component": False}
        info = core.classify_installed(bad)
        self.assertFalse(info["protected"])
        self.assertGreaterEqual(len(info["suspect_reasons"]), 2)
        good = {"name": "腾讯会议", "publisher": "腾讯科技",
                "install_location": "E:/Program Files/Tencent/WeMeet",
                "system_component": False}
        info = core.classify_installed(
            good, desktop_shortcut_names=["腾讯会议"],
            running_names=["E:/Program Files/Tencent/WeMeet/WeMeet.exe"])
        self.assertEqual(len(info["warnings"]), 2)  # 桌面图标 + 正在运行

    def test_parse_uninstall_command(self):
        exe, args = core.parse_uninstall_command(
            '"C:\\Program Files\\App\\uninstall.exe" /S')
        self.assertEqual(exe, "C:\\Program Files\\App\\uninstall.exe")
        self.assertEqual(args, ["/S"])
        self.assertEqual(core.parse_uninstall_command(""), (None, []))

    def test_leftover_delete_requires_confirmation(self):
        with self.assertRaises(PermissionError):
            core.delete_leftover_item("C:/Users/x/AppData/Local/Junk",
                                      confirmed=False)
        with self.assertRaises(PermissionError):
            core.delete_leftover_item("C:/Windows", confirmed=True)

    def test_standard_uninstall_refuses_protected(self):
        with self.assertRaises(PermissionError):
            core.standard_uninstall(
                {"name": "Windows Defender", "publisher": "Microsoft",
                 "uninstall_string": "x.exe", "system_component": True})

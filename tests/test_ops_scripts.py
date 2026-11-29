"""运维脚本的回归测试：release_notes / fetch_winsw / gen_control_box_snapshot。

为什么补这一组（评审报告 P2-1）：
`.coveragerc` 曾把 `scripts/*` 整段 omit 掉，于是「会删生产数据、会往安装包里塞二进制」
的脚本一个用例都没有。`scripts/clear_demo.py` 的外键死锁（P1-1）就是这么活到 rc3 的——
CI 的 fail_under、ruff 的 E9+F、CodeQL 三者全管不到它。

这里只测**不碰网络、不碰真实产物**的路径：哈希/段落解析/快照可重现性。
下载与写盘用 tmp_path 与 monkeypatch 隔离。
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _load(name: str):
    """按路径加载 scripts/*.py（它们不是模块级包成员，避免 import 副作用互相影响）。"""
    spec = importlib.util.spec_from_file_location(f"_ops_{name}", ROOT / "scripts" / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


# ──────────────────────────── release_notes.py ────────────────────────────


@pytest.fixture(scope="module")
def notes():
    return _load("release_notes")


class TestReleaseNotes:
    """Release 正文生成。两个注释里写明的历史事故都必须有测试守着。"""

    @pytest.mark.parametrize(
        ("tag", "expected"),
        [
            ("v0.1.4", "0.1.4"),
            ("v2.0.0-rc1", "2.0.0"),      # 预发布后缀必须剥掉，否则匹配不上 CHANGELOG
            ("v2.0.0-rc3", "2.0.0"),
            ("v1.2.3+build.7", "1.2.3"),  # build metadata 同理
            ("0.9.0", "0.9.0"),           # 没有 v 前缀也要能用
        ],
    )
    def test_base_version_strips_prerelease(self, notes, tag, expected):
        """`v2.0.0-rc1` → `2.0.0`。

        事故：原来用 `tag.lstrip("v")` 直接匹配 `## [2.0.0]`，`2.0.0-rc1` 找不到 →
        返回空串 → 「本版变更」整节静默消失，退出码却仍是 0。
        """
        assert notes._base_version(tag) == expected

    def test_section_extracts_only_this_version(self, notes):
        changelog = (
            "## [2.0.0] - 2026-11-28\n\n- 新增 S7 采集\n\n"
            "## [0.1.4] - 2026-10-01\n\n- 旧版本内容\n"
        )
        section = notes._section(changelog, "v2.0.0-rc1")
        assert "新增 S7 采集" in section
        assert "旧版本内容" not in section, "必须切到下一个二级标题为止"

    def test_build_raises_when_version_missing(self, notes, tmp_path):
        """取不到段落必须让这一步红，不能生成一份「看不出改了什么」的正文。

        事故：原实现只跳过「本版变更」小节，产出的 Markdown 完全合法、退出码 0，
        Release 页上只剩页眉和安装说明，没有任何信号。
        """
        changelog = tmp_path / "CHANGELOG.md"
        changelog.write_text("## [0.0.1] - 2020-01-01\n\n- 老内容\n", encoding="utf-8")
        with pytest.raises(SystemExit) as excinfo:
            notes.build("v9.9.9", changelog)
        assert "CHANGELOG 里找不到版本" in str(excinfo.value)

    def test_build_raises_when_changelog_absent(self, notes, tmp_path):
        """CHANGELOG 文件不存在时同样必须失败，而不是产出空正文。"""
        with pytest.raises(SystemExit):
            notes.build("v2.0.0", tmp_path / "nope.md")

    def test_build_includes_change_section_and_install(self, notes, tmp_path):
        changelog = tmp_path / "CHANGELOG.md"
        changelog.write_text("## [2.0.0] - 2026-11-28\n\n- 新增受控写入\n", encoding="utf-8")
        body = notes.build("v2.0.0", changelog)
        assert "QECS v2.0.0" in body
        assert "## 本版变更" in body
        assert "新增受控写入" in body
        assert "## 安装与升级" in body
        assert "ems2026" in body

    def test_recompute_block_only_when_needed(self, notes, tmp_path):
        """「必须重算」警告只在声明需要重算的版本出现。

        口径改过却不提示重算，是真实的业务事故（历史电量偏低约 8%）。
        """
        need = tmp_path / "need.md"
        need.write_text("## [2.0.0] - 2026-11-28\n\n- 更正小时电量口径，必须重算历史\n", encoding="utf-8")
        assert "本版必须重算历史数据" in notes.build("v2.0.0", need)

        not_need = tmp_path / "ok.md"
        not_need.write_text("## [2.0.1] - 2026-11-29\n\n- 仅修文案，无需重算\n", encoding="utf-8")
        body = notes.build("v2.0.1", not_need)
        assert "本版必须重算历史数据" not in body

    def test_main_writes_file(self, notes, tmp_path):
        changelog = tmp_path / "CHANGELOG.md"
        changelog.write_text("## [2.0.0] - 2026-11-28\n\n- 内容\n", encoding="utf-8")
        out = tmp_path / "notes.md"
        assert notes.main(["--tag", "v2.0.0", "--changelog", str(changelog), "--out", str(out)]) == 0
        assert out.is_file() and "QECS v2.0.0" in out.read_text(encoding="utf-8")


# ──────────────────────────── fetch_winsw.py ────────────────────────────


@pytest.fixture(scope="module")
def winsw():
    return _load("fetch_winsw")


class TestFetchWinsw:
    """供应链校验。核心原则：哈希不符必须失败，绝不「警告后继续」。"""

    def test_sha256_of_matches_hashlib(self, winsw, tmp_path):
        target = tmp_path / "blob.bin"
        payload = b"qecs" * 1000
        target.write_bytes(payload)
        assert winsw.sha256_of(target) == hashlib.sha256(payload).hexdigest()

    def test_require_hash_accepts_valid_constant(self, winsw, monkeypatch):
        monkeypatch.setattr(winsw, "WINSW_SHA256", "a" * 64)
        assert winsw._require_hash() == "a" * 64

    def test_require_hash_lowercases(self, winsw, monkeypatch):
        monkeypatch.setattr(winsw, "WINSW_SHA256", "ABCDEF" + "0" * 58)
        assert winsw._require_hash() == "abcdef" + "0" * 58

    @pytest.mark.parametrize("bad", ["", "   ", "a" * 63, "a" * 65, "z" * 64])
    def test_require_hash_rejects_bad_constant(self, winsw, monkeypatch, bad):
        """未填 / 长度不对 / 非十六进制，都必须退出而不是放行。

        「写一个没核实过的哈希比不写更坏——它把校验换成了恒真比较。」
        """
        monkeypatch.setattr(winsw, "WINSW_SHA256", bad)
        with pytest.raises(SystemExit) as excinfo:
            winsw._require_hash()
        assert excinfo.value.code == 1

    def test_verify_missing_file_returns_false(self, winsw, monkeypatch, tmp_path):
        monkeypatch.setattr(winsw, "TARGET", tmp_path / "absent.exe")
        assert winsw.verify("a" * 64) is False

    def test_verify_match_and_mismatch(self, winsw, monkeypatch, tmp_path):
        target = tmp_path / "WinSW.exe"
        payload = b"MZ-fake-binary"
        target.write_bytes(payload)
        monkeypatch.setattr(winsw, "TARGET", target)
        good = hashlib.sha256(payload).hexdigest()
        assert winsw.verify(good) is True
        assert winsw.verify("0" * 64) is False

    def test_main_check_mode_returns_1_when_absent(self, winsw, monkeypatch, tmp_path):
        monkeypatch.setattr(winsw, "TARGET", tmp_path / "absent.exe")
        monkeypatch.setattr(winsw, "WINSW_SHA256", "a" * 64)
        monkeypatch.setattr(sys, "argv", ["fetch_winsw.py", "--check"])
        assert winsw.main() == 1

    def test_print_hash_mode(self, winsw, monkeypatch, tmp_path, capsys):
        target = tmp_path / "WinSW.exe"
        payload = b"abc"
        target.write_bytes(payload)
        monkeypatch.setattr(winsw, "TARGET", target)
        monkeypatch.setattr(sys, "argv", ["fetch_winsw.py", "--print-hash"])
        assert winsw.main() == 0
        assert hashlib.sha256(payload).hexdigest() in capsys.readouterr().out

    def test_print_hash_missing_returns_1(self, winsw, monkeypatch, tmp_path):
        monkeypatch.setattr(winsw, "TARGET", tmp_path / "absent.exe")
        monkeypatch.setattr(sys, "argv", ["fetch_winsw.py", "--print-hash"])
        assert winsw.main() == 1

    def test_check_mode_passes_when_hash_matches(self, winsw, monkeypatch, tmp_path):
        target = tmp_path / "WinSW.exe"
        payload = b"already-there"
        target.write_bytes(payload)
        monkeypatch.setattr(winsw, "TARGET", target)
        monkeypatch.setattr(winsw, "WINSW_SHA256", hashlib.sha256(payload).hexdigest())
        monkeypatch.setattr(sys, "argv", ["fetch_winsw.py", "--check"])
        assert winsw.main() == 0, "已存在且哈希匹配必须跳过，可重复执行"

    def test_download_discards_partial_on_hash_mismatch(self, winsw, monkeypatch, tmp_path):
        """下载内容哈希不符时必须丢弃临时文件，不能留下半个成品。

        「半个文件被当成成品」会让断网现场装出一个损坏的服务。
        """
        target = tmp_path / "windows" / "WinSW.exe"

        class FakeResponse:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                return b"tampered-content"

        monkeypatch.setattr(winsw, "TARGET", target)
        monkeypatch.setattr(winsw.urllib.request, "urlopen", lambda *a, **kw: FakeResponse())
        assert winsw.download("0" * 64) == 1
        assert not target.exists()
        assert not target.with_suffix(".exe.part").exists(), "临时文件必须被清掉"

    def test_download_saves_on_match(self, winsw, monkeypatch, tmp_path):
        target = tmp_path / "windows" / "WinSW.exe"
        payload = b"good-binary"

        class FakeResponse:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                return payload

        monkeypatch.setattr(winsw, "TARGET", target)
        monkeypatch.setattr(winsw.urllib.request, "urlopen", lambda *a, **kw: FakeResponse())
        expected = hashlib.sha256(payload).hexdigest()
        assert winsw.download(expected) == 0
        assert target.read_bytes() == payload

    def test_download_handles_network_error(self, winsw, monkeypatch, tmp_path):
        target = tmp_path / "windows" / "WinSW.exe"

        def boom(*args, **kwargs):
            raise winsw.urllib.error.URLError("no route to host")

        monkeypatch.setattr(winsw, "TARGET", target)
        monkeypatch.setattr(winsw.urllib.request, "urlopen", boom)
        assert winsw.download("a" * 64) == 1


# ──────────────────── make_version_info.py ────────────────────


@pytest.fixture(scope="module")
def version_info():
    return _load("make_version_info")


class TestMakeVersionInfo:
    """PyInstaller 版本资源。事故点：主干 tag 的数字被当成主版本号。"""

    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            ("v0.1.4", (0, 1, 4, 0)),
            ("0.1.4", (0, 1, 4, 0)),
            ("2.0.0-rc1", (2, 0, 0, 0)),
            ("v2.0.0-rc3", (2, 0, 0, 0)),
            ("  1.2.3  ", (1, 2, 3, 0)),          # 两端空白要容忍
        ],
    )
    def test_parse_version_valid(self, version_info, text, expected):
        assert version_info.parse_version(text) == expected

    @pytest.mark.parametrize(
        "text",
        ["dev-2120610", "dev", "", "main", "1.2", "1", "abc", "v-1.2.3"],
    )
    def test_parse_version_rejects_non_semver(self, version_info, text):
        """非语义化版本一律退回 0.0.0.0。

        事故：旧实现把 `dev-2120610` 里的数字全抓出来当主版本，得到
        `filevers=(2120610,0,0,0)`，超过 WORD 上限 → PyInstaller 挂掉，
        而且只在「推主干」时挂、「打 tag」时正常，最难定位的那种组合。
        """
        assert version_info.parse_version(text) == (0, 0, 0, 0)

    def test_parse_version_clamps_to_word_max(self, version_info):
        """每段必须 ≤ 65535（Windows 版本资源是 WORD），超了截断而不是让 PyInstaller 拒编。"""
        big = version_info._MAX_FIELD + 12345
        assert version_info.parse_version(f"{big}.{big}.{big}") == (
            version_info._MAX_FIELD,
            version_info._MAX_FIELD,
            version_info._MAX_FIELD,
            0,
        )

    def test_main_writes_version_resource(self, version_info, tmp_path):
        out = tmp_path / "build" / "version_info.txt"
        assert version_info.main(["--version", "v2.0.0-rc1", "--out", str(out)]) == 0
        compact = out.read_text(encoding="utf-8").replace(" ", "")
        assert "filevers=(2,0,0,0)" in compact
        assert "prodvers=(2,0,0,0)" in compact
        assert "2.0.0-rc1" in compact, "显示用版本号要保留完整 tag（只剥 v 前缀）"

    def test_main_defaults_to_zero_when_version_empty(self, version_info, tmp_path):
        out = tmp_path / "vi.txt"
        assert version_info.main(["--version", "  ", "--out", str(out)]) == 0
        assert "filevers=(0,0,0,0)" in out.read_text(encoding="utf-8").replace(" ", "")


# ──────────────────── gen_control_box_snapshot.py ────────────────────


@pytest.fixture(scope="module")
def snapshot_gen():
    return _load("gen_control_box_snapshot")


class TestControlBoxSnapshot:
    """快照可重现性：表由机器读出，而不是人手抄。"""

    def test_build_has_expected_shape(self, snapshot_gen):
        payload = snapshot_gen.build()
        assert payload["schema"] == snapshot_gen.SCHEMA
        assert payload["generated_by"] == "scripts/gen_control_box_snapshot.py"
        assert isinstance(payload["boxes"], dict) and payload["boxes"], "必须解析出控件盒"
        assert isinstance(payload["box_props"], list)

    def test_dump_is_stable(self, snapshot_gen):
        """同一份数据必须产出逐字相同的文本，否则 --check 永远红。"""
        payload = snapshot_gen.build()
        assert snapshot_gen.dump(payload) == snapshot_gen.dump(payload)

    def test_dump_preserves_chinese(self, snapshot_gen):
        text = snapshot_gen.dump({"note": "空盒 {} 是有意保留的"})
        assert "空盒" in text, "ensure_ascii=False 才能保留中文"

    def test_check_mode_passes_against_committed_snapshot(self, snapshot_gen, monkeypatch):
        """仓库里的快照必须与当前解析器一致 —— 这条守住「没人手改过这张表」。"""
        monkeypatch.setattr(sys, "argv", ["gen_control_box_snapshot.py", "--check"])
        assert snapshot_gen.main() == 0

    def test_check_mode_fails_when_snapshot_absent(self, snapshot_gen, monkeypatch, tmp_path):
        monkeypatch.setattr(snapshot_gen, "SNAPSHOT", tmp_path / "absent.json")
        monkeypatch.setattr(sys, "argv", ["gen_control_box_snapshot.py", "--check"])
        assert snapshot_gen.main() == 1

    def test_check_mode_detects_tampering(self, snapshot_gen, monkeypatch, tmp_path):
        """快照被手改过 → --check 必须红，并提示去看 git diff。"""
        tampered = tmp_path / "snapshot.json"
        tampered.write_text("{}\n", encoding="utf-8")
        monkeypatch.setattr(snapshot_gen, "SNAPSHOT", tampered)
        monkeypatch.setattr(sys, "argv", ["gen_control_box_snapshot.py", "--check"])
        assert snapshot_gen.main() == 1

    def test_empty_box_is_kept_not_filtered(self, snapshot_gen):
        """空盒 `{}` 是真实信息（该选择器没盒声明），不许被 if box 过滤掉。

        注释里专门写了这条：过滤掉就把「没有声明」和「没收录」混成了一件事。
        """
        payload = snapshot_gen.build()
        values = list(payload["boxes"].values())
        assert any(v == {} for v in values), "应至少存在一个空盒，否则解析规则把空盒吞了"

    def test_dump_roundtrips_through_json(self, snapshot_gen):
        payload = snapshot_gen.build()
        assert json.loads(snapshot_gen.dump(payload)) == payload

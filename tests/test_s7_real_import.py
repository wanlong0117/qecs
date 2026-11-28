"""真实 python-snap7 导入链的守门测试（不 monkeypatch 任何东西）。

为什么需要这个文件：v2.0.0-rc1 打出来的包里 S7 功能完全不可用，而 CI 是全绿的。
根因不是「CI 没装 python-snap7」——`requirements-dev.txt` 第一行就是
`-r requirements.txt`，它装了。根因是**没有任何测试断言导入链本身成功**：

    · `tests/test_s7_real_import.py` 之外的 S7 用例全都 monkeypatch 掉
      `SiemensS7Client`（或直接测纯函数 `merge_s7_blocks` / `decode_s7_bytes`），
      真实 `snap7.client.Client()` 从未被实例化过；
    · 于是 `siemens_s7` 顶部那个「先试 `snap7.type` 再退回 `snap7.types`」的双层 try
      一旦失配（而它确实失配了：`snap7.type` 不存在，`snap7.types` 里也没有 `Parameter`），
      外层 `except ImportError` 就把 `snap7` 置成 `None`，**所有测试照样绿**。

这就是「测试覆盖了功能，却没有覆盖功能的入口」的典型形态：被测的是我们自己写的
解析逻辑，不是「包能不能用」。所以本文件的前半段刻意**只调用真实入口**，一条
monkeypatch 都不打。

文件的**后半段**（`_open_client` 两条）例外，并且例外是有界的：那里替换的是
`snap7.client.Client` 这个**句柄**，不是导入链。要验的东西也不同——前半段验
「包能不能导入」，后半段验「我们传进去的参数序号对不对」。后者是我们的代码，
不该用「连一台真 PLC」来验（那会让用例变成环境依赖）。

依赖缺失时 `pytest.skip` 而不是失败：这是给现场机器跑的库（`requirements.txt` 里
python-snap7 是运行时依赖，不是 dev 依赖），但开发者本地可能没装。skip 理由写清楚，
免得有人把 `1 skipped` 读成「这条测试没用」。
"""
from __future__ import annotations

import pytest

import siemens_s7

pytestmark = pytest.mark.filterwarnings("ignore::DeprecationWarning")


def _probe_package() -> str | None:
    """独立探针：**绕开 `siemens_s7`**，直接问「python-snap7 这个包本身装没装」。

    这个函数的存在理由，是本文件第一版踩到的那个坑，值得写在这里：
    第一版把 skip 判据写成 `siemens_s7.snap7 is not None`，也就是「我们的导入链成没成」。
    结果把导入链改回错误写法之后，`siemens_s7.snap7` 变成 None →
    **全部用例 skip → 6 skipped，全绿**。也就是说那条守卫在它要防的那个 bug 出现时
    恰好不说话——和它要防的东西犯了同一个错。

    两个条件只在「包装了但我们的导入链坏了」时不同，而那正是 RC1 的 bug。
    所以判据必须落在**包**上，不能落在**我们**上：

        包不可导入        → skip（这是环境问题，不是代码问题）
        包可导入但我们为 None → **失败**（这是我们自己的导入链坏了）
    """
    try:
        import snap7  # noqa: F401  # 只为探测，故意不复用 siemens_s7 的导入结果
    except ImportError as exc:
        return f"{type(exc).__name__}: {exc}"
    return None


_PACKAGE_ERROR: str | None = _probe_package()
PACKAGE_AVAILABLE: bool = _PACKAGE_ERROR is None
SNAP7_SKIP_REASON: str = (
    "当前环境未安装 python-snap7（探针 `import snap7` 本身就失败），无法验证导入链；"
    "这不是「通过」，是「没测」。CI 装了 requirements-dev.txt（含 -r requirements.txt），"
    "应当会真跑这几条。"
    f"探针拿到的错误：{_PACKAGE_ERROR}"
)


def test_snap7_module_is_importable() -> None:
    """`siemens_s7.snap7` 必须非 None —— 这是「S7 功能到底能不能用」的唯一开关。"""
    if not PACKAGE_AVAILABLE:
        pytest.skip(SNAP7_SKIP_REASON)
    assert siemens_s7.snap7 is not None, (
        "python-snap7 装好了但 siemens_s7.snap7 仍为 None，说明模块顶部的导入链失配；"
        f"真实 ImportError：{siemens_s7._SNAP7_IMPORT_ERROR}"
    )


def test_areas_enum_is_imported() -> None:
    """`Areas` 必须是 `snap7.types.Areas` 这个枚举本身（不是 `.value`）。"""
    if not PACKAGE_AVAILABLE:
        pytest.skip(SNAP7_SKIP_REASON)
    assert siemens_s7.Areas is not None, (
        "Areas 为 None：`read_area(area: Areas, ...)` 会直接崩，且采集侧无法区分存储区"
    )
    assert siemens_s7.Areas.DB.value == 132, (
        f"Areas.DB.value 应为 132（S7 协议常量），实际 {siemens_s7.Areas.DB.value}"
    )


def test_timeout_constants_are_the_module_level_ints() -> None:
    """超时是模块级 int 常量 4 / 5，`set_param` 要的就是这两个数。

    这里断言的是**数值**而不是「非 None」：`set_param` 的签名是 `(number: int, value: int)`，
    传错常量不会报错，只会把发送超时设成别的参数（例如把 RecvTimeout 当 SendTimeout 用），
    那种错在真机上表现为「偶发超时」，最难查。
    """
    if not PACKAGE_AVAILABLE:
        pytest.skip(SNAP7_SKIP_REASON)
    assert siemens_s7.SendTimeout == 4, f"SendTimeout 应为 4，实际 {siemens_s7.SendTimeout!r}"
    assert siemens_s7.RecvTimeout == 5, f"RecvTimeout 应为 5，实际 {siemens_s7.RecvTimeout!r}"


def test_resolve_area_maps_to_enum_members() -> None:
    """`_resolve_area` 必须返回枚举成员：`read_area` 的形参注解就是 `Areas`。"""
    if not PACKAGE_AVAILABLE:
        pytest.skip(SNAP7_SKIP_REASON)
    assert siemens_s7._resolve_area("DB").value == 132
    # M/I/Q 是现场惯用写法，MK/PE/PA 是协议文档写法，两套必须映射到同一个成员
    assert siemens_s7._resolve_area("M") is siemens_s7._resolve_area("MK")
    assert siemens_s7._resolve_area("I") is siemens_s7._resolve_area("PE")
    assert siemens_s7._resolve_area("Q") is siemens_s7._resolve_area("PA")
    with pytest.raises(siemens_s7.S7Error, match="不支持的 S7 存储区"):
        siemens_s7._resolve_area("XX")


def test_client_handle_can_be_created_and_configured() -> None:
    """句柄能建、`set_param` 不抛——只验到这一步，**绝不 connect**。

    连真 PLC 会把这条测试变成环境依赖（有 PLC 才绿），而我们要验的是
    「python-snap7 的 API 形状与本项目调用的写法是否还对得上」。
    `set_param(SendTimeout, 1000)` 恰好同时校验了三件事：常量是 int、
    序号被接受、`set_param` 的参数顺序没变。
    """
    if not PACKAGE_AVAILABLE:
        pytest.skip(SNAP7_SKIP_REASON)
    client = siemens_s7.snap7.client.Client()
    try:
        client.set_param(siemens_s7.SendTimeout, 1000)
        client.set_param(siemens_s7.RecvTimeout, 1000)
    finally:
        client.destroy()


def test_import_error_text_is_preserved_for_diagnosis() -> None:
    """装好了就必须没有残留错误；没装则必须有原文（供 `ensure_snap7_loaded` 带上）。"""
    if PACKAGE_AVAILABLE:
        assert siemens_s7._SNAP7_IMPORT_ERROR is None, (
            "导入成功却仍记着一条导入错误，说明顶部 except 分支被走到了但没清干净"
        )
        return
    assert siemens_s7._SNAP7_IMPORT_ERROR, (
        "python-snap7 不可用但没留下 ImportError 原文——"
        "`ensure_snap7_loaded()` 会回一句「未安装请 pip install」，"
        "而真实原因（导入链失配 / DLL 缺失）就永久丢失了"
    )


# ---------------------------------------------------------------------------
# 后半段：验「我们的调用约定」，替换的只是 Client 句柄
# ---------------------------------------------------------------------------


class _RecordingClient:
    """记录 `set_param` 收到的 (参数序号, 值) 与 `connect` 的参数。

    刻意**只实现被调用到的那几个方法**：`_open_client` 若改成调用别的方法，
    这里会以 AttributeError 而不是「断言通过」暴露出来——一行沉默的
    `assert ... is not None` 是抓不到调用约定变化的。
    """

    def __init__(self) -> None:
        self.params: list[tuple[int, int]] = []
        self.connected: tuple[str, int, int, int] | None = None
        self.destroyed: bool = False
        self.lib_location: str | None = None

    def set_param(self, number: int, value: int) -> None:
        self.params.append((int(number), int(value)))

    def connect(self, host: str, rack: int, slot: int, port: int) -> None:
        self.connected = (host, int(rack), int(slot), int(port))

    def destroy(self) -> None:
        self.destroyed = True


class _RecordingClientFactory:
    """可调用的假 Client 工厂：记下 `lib_location`，返回同一个 recorder。"""

    def __init__(self) -> None:
        self.client = _RecordingClient()
        self.calls: list[dict[str, object]] = []

    def __call__(self, *args: object, **kwargs: object) -> _RecordingClient:
        self.calls.append(dict(kwargs))
        location = kwargs.get("lib_location")
        if isinstance(location, str):
            self.client.lib_location = location
        return self.client


def test_open_client_passes_timeout_ordinals_not_enum_members(monkeypatch) -> None:
    """`_open_client` 必须把 4 / 5 这两个**序号**传给 `set_param`。

    这条防的是旧写法 `client.set_param(Parameter.SendTimeout, ...)`：
    `Parameter` 在 python-snap7 1.4.1 里根本不存在，一旦真跑 `_open_client`
    就是 `AttributeError: 'NoneType' object has no attribute 'SendTimeout'`。
    而它**不会**被导入链测试抓到（导入那一步已经把 `Parameter` 置成 None 了），
    也不会被任何 monkeypatch 掉 SiemensS7Client 的用例抓到——所以单列一条。

    断言的是顺序与数值，不是「非空」：`set_param` 的签名是 `(number, value)`，
    两个常量写反不会报错，只会让接收超时变成 4 秒、发送超时变成 5 秒。
    """
    if not PACKAGE_AVAILABLE:
        pytest.skip(SNAP7_SKIP_REASON)
    factory = _RecordingClientFactory()
    monkeypatch.setattr(siemens_s7.snap7.client, "Client", factory)
    client = siemens_s7.SiemensS7Client("192.168.10.21", port=102, rack=0, slot=1, timeout_ms=2500)
    opened = client._open_client()
    assert opened is factory.client

    assert factory.client.params == [(4, 2500), (5, 2500)], (
        f"set_param 收到的应是 [(4, 2500), (5, 2500)]（SendTimeout=4、RecvTimeout=5），"
        f"实际 {factory.client.params}"
    )
    assert factory.client.connected == ("192.168.10.21", 0, 1, 102)


def test_ensure_snap7_loaded_message_carries_the_real_import_error(monkeypatch) -> None:
    """不可用时抛出的文案必须带上真实 ImportError 原文。

    「未安装 python-snap7（请执行 pip install ...）」在包**已安装**时是有害的：
    现场会去反复重装，而真因（导入链失配 / DLL 加载失败）被这句话盖住。
    这里把 `snap7` 置 None 并伪造一条原文，断言它出现在异常信息里。
    """
    monkeypatch.setattr(siemens_s7, "snap7", None)
    monkeypatch.setattr(
        siemens_s7, "_SNAP7_IMPORT_ERROR",
        "ImportError: cannot import name 'SendTimeout' from 'snap7.types'",
    )
    with pytest.raises(siemens_s7.S7Error) as excinfo:
        siemens_s7.ensure_snap7_loaded()
    message = str(excinfo.value)
    assert "cannot import name 'SendTimeout'" in message, (
        f"真实导入错误没被带出来，现场只能看到一句「未安装」：{message}"
    )
    assert "pip install python-snap7" in message, (
        "没装包时的下一步动作还是要给的，否则新手不知道装什么"
    )


# ---------------------------------------------------------------------------
# dll 路径块：只有 frozen + Windows 才暴露，但**逻辑本身可以在这里测**
# ---------------------------------------------------------------------------
# 这一块是 rc1 的第二个 P0。原来的实现是：
#
#     if is_frozen():
#         for dll_path in (...):
#             if dll_path.exists():
#                 snap7.common.load_library(str(dll_path))
#                 break
#
# 看起来「加载了 dll」。但 `snap7.common.load_library()` 是**纯函数**
# （`return cdll.LoadLibrary(path)`），不设置任何模块级全局状态，`@cache` 只缓存返回值。
# 所以「拿到路径 → 调它 → 丢掉返回值」等于什么都没做：`Client()` 仍会自己去
# `_find_in_package()` 找，找不到就抛「你可能在从源码安装」。
#
# 更麻烦的是**源码环境测不出来**：`is_frozen()` 为 False，上面整段被跳过，
# 而 `_find_in_package()` 恰好命中 site-packages 里的那份。于是
# 「跑了一遍没报错」被当成了「dll 逻辑没问题」——验证的是「什么都没做也没报错」。
#
# 下面这几条不打包、不联网，只把 `is_frozen`/`resource_dir` 换成假的，
# 就能在 macOS 上守住整块逻辑。**这是本文件里最"不真实"的一组测试，
# 也是唯一能在 CI 上跑到的一组。**


def _fake_frozen(monkeypatch, tmp_path, *dll_parts: tuple[str, ...]):
    """把「frozen 环境」模拟出来：is_frozen 为真、resource_dir 指向 tmp_path。"""
    monkeypatch.setattr(siemens_s7, "_DLL_LOADED", False)
    monkeypatch.setattr(siemens_s7, "_DLL_PATH", None)
    monkeypatch.setattr(siemens_s7, "is_frozen", lambda: True)
    monkeypatch.setattr(siemens_s7, "resource_dir", lambda: tmp_path)
    made: list[object] = []
    for parts in dll_parts:
        target = tmp_path.joinpath(*parts)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"\x00")
        made.append(target)
    return made


def test_ensure_snap7_loaded_returns_path_in_snap7_lib(monkeypatch, tmp_path) -> None:
    """frozen 时找到 dll 必须**返回路径**，且首选 `snap7/lib/`。

    `snap7/lib/` 是 python-snap7 自己认的位置（`_find_in_package()` 写死
    `<包目录>/lib/<lib名>`）。返回它交给 `Client(lib_location=...)`，
    那条「任何读失败都谎报找不到 dll」的路径才会消失。
    """
    if not PACKAGE_AVAILABLE:
        pytest.skip(SNAP7_SKIP_REASON)
    lib_parts: tuple[str, ...] = ("snap7", "lib", siemens_s7._SNAP7_LIB_NAME)
    _fake_frozen(monkeypatch, tmp_path, lib_parts)
    picked = siemens_s7.ensure_snap7_loaded()
    assert picked is not None, (
        "ensure_snap7_loaded() 返回 None：dll 找到了却没交出去，"
        "Client() 仍会走 _find_in_package() 找不到"
    )
    assert picked == str(tmp_path.joinpath(*lib_parts))
    assert siemens_s7._DLL_PATH == picked


def test_ensure_snap7_loaded_prefers_lib_over_flat_layout(monkeypatch, tmp_path) -> None:
    """两处都有时必须选 `snap7/lib/` 那一份（不是「先找到哪个算哪个」）。

    顺序有实际后果：平铺那份是旧布局，`_find_in_package()` 认不到；
    选错就等于整个 dll 块没生效，而日志上看起来「找到了」。
    """
    if not PACKAGE_AVAILABLE:
        pytest.skip(SNAP7_SKIP_REASON)
    lib_parts: tuple[str, ...] = ("snap7", "lib", siemens_s7._SNAP7_LIB_NAME)
    flat_parts: tuple[str, ...] = ("snap7", siemens_s7._SNAP7_LIB_NAME)
    _fake_frozen(monkeypatch, tmp_path, flat_parts, lib_parts)
    picked = siemens_s7.ensure_snap7_loaded()
    assert picked == str(tmp_path.joinpath(*lib_parts)), (
        f"应优先 snap7/lib/，实际选了 {picked}"
    )


def test_ensure_snap7_loaded_returns_none_when_dll_absent(monkeypatch, tmp_path) -> None:
    """dll 不在时返回 None 而**不抛**：让 python-snap7 自己报它那句原文。

    我们抢先抛一句自己的想法会把「dll 没打进包」和「dll 打进去了但路径不对」
    合并成同一条消息——而这两件事的修法完全不同（改 spec / 改代码）。
    """
    if not PACKAGE_AVAILABLE:
        pytest.skip(SNAP7_SKIP_REASON)
    _fake_frozen(monkeypatch, tmp_path)  # 一个 dll 都不造
    assert siemens_s7.ensure_snap7_loaded() is None


def test_open_client_hands_the_dll_path_to_client(monkeypatch, tmp_path) -> None:
    """`_open_client` 必须把 `ensure_snap7_loaded()` 的返回值喂给 `Client(lib_location=)`。

    这是整个 dll 块的**最后一环**，也是最容易漏的一环：路径找对了、返回了，
    但 `_open_client` 不传下去，一切照旧。旧实现正是断在这里（连返回都没有）。
    """
    if not PACKAGE_AVAILABLE:
        pytest.skip(SNAP7_SKIP_REASON)
    lib_parts: tuple[str, ...] = ("snap7", "lib", siemens_s7._SNAP7_LIB_NAME)
    made = _fake_frozen(monkeypatch, tmp_path, lib_parts)
    expected: str = str(made[0])

    factory = _RecordingClientFactory()
    monkeypatch.setattr(siemens_s7.snap7.client, "Client", factory)
    client = siemens_s7.SiemensS7Client("192.168.10.21")
    client._open_client()

    assert factory.calls, "Client() 没被调用"
    assert factory.calls[0].get("lib_location") == expected, (
        "Client 没有收到 lib_location，dll 路径白找了；"
        f"实际 kwargs={factory.calls[0]}"
    )

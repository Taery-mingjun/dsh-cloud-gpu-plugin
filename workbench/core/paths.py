# -*- coding: utf-8 -*-
"""运行路径解析：把程序资源、运行数据与用户扩展分开。

默认源码运行仍使用仓库内 data/，保持开发/测试行为；冻结后的桌面发行版
使用操作系统用户数据目录。所有目录均可由环境变量覆盖，且不依赖当前工作目录。
"""
import ntpath
import os
import sys
from pathlib import Path

PRODUCT_ROOT = Path(__file__).resolve().parent.parent


def _env_value(env, key):
    value = env.get(key, "")
    return value.strip() if isinstance(value, str) else ""


def _absolute_override(env, key, platform=None):
    raw = _env_value(env, key)
    if not raw:
        return None
    path = Path(raw).expanduser()
    platform = sys.platform if platform is None else platform
    # Permit native Windows absolute paths in cross-platform tests and tooling.
    # Do not call POSIX Path.resolve() on a Windows path when running on POSIX.
    windows_absolute = platform == "win32" and ntpath.isabs(raw)
    if not path.is_absolute() and not windows_absolute:
        raise ValueError("%s must be an absolute path" % key)
    if windows_absolute and os.name != "nt":
        return Path(raw)
    return path.resolve()


def resolve_user_root(env=None, home=None, platform=None):
    """Return the per-user application root without creating it."""
    env = os.environ if env is None else env
    override = _absolute_override(env, "FORGE_USER_DIR", platform)
    if override is not None:
        return override

    home_path = Path.home() if home is None else Path(home)
    platform = sys.platform if platform is None else platform
    if platform == "win32":
        root = (_absolute_override(env, "LOCALAPPDATA", platform)
                or _absolute_override(env, "APPDATA", platform)
                or home_path / "AppData" / "Local")
    elif platform == "darwin":
        root = home_path / "Library" / "Application Support"
    else:
        root = _absolute_override(env, "XDG_DATA_HOME", platform) or home_path / ".local" / "share"
    user_root = root / "CloudGPUWorkbench"
    return user_root if platform == "win32" and os.name != "nt" else user_root.resolve()


def resolve_data_dir(env=None, product_root=None, frozen=None, home=None, platform=None):
    """Resolve runtime data; source checkout stays portable, frozen app uses user data."""
    env = os.environ if env is None else env
    override = _absolute_override(env, "FORGE_DATA_DIR", platform)
    if override is not None:
        return override
    if frozen is None:
        frozen = bool(getattr(sys, "frozen", False))
    if frozen:
        return resolve_user_root(env=env, home=home, platform=platform) / "data"
    root = PRODUCT_ROOT if product_root is None else Path(product_root)
    return (root / "data").resolve()


def resolve_addons_dir(env=None, home=None, frozen=None, platform=None):
    """Resolve the user extension directory; FORGE_ADDONS_DIR remains compatible."""
    env = os.environ if env is None else env
    override = _absolute_override(env, "FORGE_ADDONS_DIR", platform)
    if override is not None:
        return override
    if frozen is None:
        frozen = bool(getattr(sys, "frozen", False))
    if frozen:
        return resolve_user_root(env=env, home=home, platform=platform) / "addons"
    home_path = Path.home() if home is None else Path(home)
    return (home_path / ".cloud-gpu-workbench" / "addons").resolve()


def resolve_data_updates_dir(env=None, home=None, platform=None):
    """Resolve immutable downloaded data versions under the per-user data root."""
    return resolve_user_root(env=env, home=home, platform=platform) / "data-updates"

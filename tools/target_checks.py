"""Compatibility rules shared by build, package verification and deployment."""
import re

import aster_board


def valid_app_id(value):
    """Match firmware IDs, including FAT's trailing-dot alias rule."""
    return (isinstance(value, str) and ".." not in value and not value.endswith(".")
            and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,62}", value) is not None)


def version(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,3}(?:\.[0-9]{1,3}){1,2}", value):
        raise ValueError("invalid ABI version: " + repr(value))
    parts = tuple(map(int, value.split(".")))
    if max(parts) > 255:
        raise ValueError("invalid ABI version: " + repr(value))
    return parts + (0,) * (3 - len(parts))


def validate_abi(abi, target_abi):
    """Both package versions and the selected target must match this SDK's ABI family."""
    if not isinstance(abi, dict):
        raise ValueError("invalid application ABI")
    minimum = version(abi.get("min"))
    built = version(abi.get("target"))
    device = version(target_abi)
    sdk = version(aster_board.API["abi"])
    if not minimum[0] == built[0] == device[0] == sdk[0] or minimum > min(device, built):
        raise ValueError(f"incompatible application/device ABI: min={abi['min']}, "
                         f"target={abi['target']}, device={target_abi}, SDK={aster_board.API['abi']}")


def validate_supported_boards(boards):
    if not isinstance(boards, list) or len(boards) > 8:
        raise ValueError("supported_boards must be a list of up to 8 device board IDs")
    for board in boards:
        if not isinstance(board, str) or not re.fullmatch(r"[a-zA-Z0-9_.-]{1,39}", board):
            raise ValueError("invalid device board ID in supported_boards: " + repr(board))


def validate_access(manifest):
    permissions = manifest.get("permissions", [])
    if (not isinstance(permissions, list)
            or any(not isinstance(name, str) or name not in aster_board.API["permissions"]
                   for name in permissions)
            or len(set(permissions)) != len(permissions)):
        raise ValueError("invalid or duplicate application permissions")
    extensions = manifest.get("file_types", [])
    if (not isinstance(extensions, list) or len(extensions) > 8
            or any(not isinstance(ext, str) or not re.fullmatch("[a-z0-9]{1,12}", ext)
                   for ext in extensions) or len(set(extensions)) != len(extensions)):
        raise ValueError("file_types must list up to 8 distinct lowercase extensions without dots")
    if extensions and not {"fs", "sd"}.issubset(permissions):
        raise ValueError("file_types requires fs and sd permissions")
    ime = manifest.get("input_method", False)
    if not isinstance(ime, bool) or (ime and "ime" not in permissions):
        raise ValueError("input_method must be boolean and requires ime permission when enabled")


def validate_manifest(manifest, target):
    validate_supported_boards(manifest.get("supported_boards", []))
    validate_access(manifest)
    requires = manifest.get("requires", [])
    if not isinstance(requires, list) or len(requires) > 8:
        raise ValueError("requires must be a list of up to 8 capability names")
    for name in requires:
        if not isinstance(name, str) or name not in aster_board.API["feature_bits"]:
            raise ValueError("unknown required capability: " + repr(name))
    app_id = manifest.get("id", "")
    if not valid_app_id(app_id):
        raise ValueError("invalid application identifier")
    if manifest.get("product") != "aster":
        raise ValueError("package is not an Aster application")
    if manifest.get("target_id") != target["id"]:
        raise ValueError("package target does not match selected platform")
    validate_abi(manifest.get("abi"), target["abi"])
    memory = manifest.get("memory", {})
    initial, maximum, stack = (int(memory.get(k, 0)) for k in ("initial", "max", "stack"))
    # The manifest fields are uint32. The firmware measures the board's free PSRAM.
    if initial <= 0 or initial > 0xFFFFFFFF or initial % 65536 or stack <= 0 or stack >= initial:
        raise ValueError("invalid initial memory/stack for target")
    if maximum and (maximum > 0xFFFFFFFF or maximum % 65536 or maximum < initial):
        raise ValueError("invalid maximum memory for target")
    limit = target.get('memory', {}).get('max_linear', 0)
    if limit and max(initial, maximum) > limit:
        raise ValueError("application memory exceeds selected hardware ceiling")


def validate_app(app, target):
    if not valid_app_id(app.id):
        raise ValueError("app.id must be a safe package identifier (max 63 characters)")
    validate_manifest({"id": app.id, "product": "aster", "target_id": target["id"],
                       "abi": {"min": app.abi_min, "target": app.abi},
                       "requires": app.requires, "permissions": getattr(app, "permissions", []),
                       "file_types": getattr(app, "file_types", []),
                       "input_method": getattr(app, "input_method", False),
                       "memory": {"initial": app.initial_memory, "max": app.max_memory,
                                  "stack": app.stack}}, target)


def validate_device(pong, target, requires=(), *, manifest=None, previous=None):
    """Return the validated identity for subsequent probes of this connection."""
    fields = {}
    for token in pong.split():
        key, sep, value = token.partition("=")
        if sep:
            if key in fields:
                raise ValueError("duplicate device field: " + key)
            fields[key] = value
    if not pong.startswith("PONG ") or fields.get("product") != "aster":
        raise ValueError("connected device is not Aster firmware")
    if fields.get("target") != target["id"]:
        raise ValueError("connected device target does not match selected platform")
    device, required = version(fields.get("abi", "")), version(target["abi"])
    if not device[0] == required[0] == version(aster_board.API["abi"])[0] or device < required:
        raise ValueError("connected firmware ABI differs from target release")
    if fields.get("sd") != "1":
        raise ValueError("device storage is not mounted")

    board = fields.get("board")
    if board is not None or manifest is not None or target.get("board_id"):
        if not board or not re.fullmatch(r"[a-zA-Z0-9_.-]{1,39}", board):
            raise ValueError("device did not report a valid board ID")
    if target.get("board_id") and board != target["board_id"]:
        raise ValueError(f"connected board {board} differs from selected hardware {target['board_id']}")
    if previous is not None and (previous.get("board") != board or version(previous["abi"]) != device):
        raise ValueError("device board or ABI changed between probes")
    if manifest is not None:
        if manifest.get("supported_boards") and board not in manifest["supported_boards"]:
            raise ValueError(f"package supported_boards excludes connected board {board}")
        requires = manifest.get("requires", [])
    bits = aster_board.API["feature_bits"]
    if requires:
        if not re.fullmatch(r"[0-9a-fA-F]{1,16}", fields.get("caps", "")):
            raise ValueError("device did not report valid runtime capabilities")
        caps = int(fields["caps"], 16)
        missing = [name for name in requires if name not in bits or not caps & (1 << bits[name])]
        if missing:
            raise ValueError("device mode/configuration lacks capabilities: " + ", ".join(missing))
    return fields

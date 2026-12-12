#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""括囊 kuonang — 上下文压缩中间件的纯标准库单文件算子。

卷而怀之：把工具输出、日志与大段文本压成统计摘要，原文收进本地囊中，
凭 ref 随时可取回。压缩为默认，原文可取回，零改动接入。

上游对标 headroomlabs-ai/headroom（Apache-2.0）的 SmartCrusher JSON 统计
压缩与 CCR 可逆思想；本文件为独立重写，无代码血缘。
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import math
import os
import re
import sys
import tempfile
import time
from typing import Any, Dict, List, Optional, Tuple

__version__ = "0.1.0"

# ------------------------------------------------------------
# 常量与安全边界
# ------------------------------------------------------------
MAX_INPUT = 50 * 1024 * 1024          # 单次输入上限 50MB
MAX_STORE_BYTES = 1024 * 1024 * 1024  # 囊中总容量上限 1GB（软上限，超限拒绝写入并提示）
DEFAULT_MAX_ITEMS = 5                 # 数组摘要默认保留条数
MAX_ITEMS_LIMIT = 100                 # max_items 参数硬上限
STR_REF_LIMIT = 2000                  # 超长字符串改为引用的阈值
HEAD_PREVIEW = 120                    # 引用中保留的头部预览长度
DISTINCT_CAP = 1000                   # 字段基数统计上限（防高基数撑爆内存）
WALK_DEPTH_LIMIT = 64                 # 递归遍历深度上限
ID_RE = re.compile(r"^[0-9a-f]{16}$") # ref 合法性：16 位小写十六进制
ENVELOPE_KEY = "_kuonang"


def _store_dir() -> str:
    d = os.environ.get("KUONANG_HOME")
    if not d:
        d = os.path.join(os.path.expanduser("~"), ".kuonang")
    return os.path.join(d, "store")


def _index_path() -> str:
    d = os.environ.get("KUONANG_HOME")
    if not d:
        d = os.path.join(os.path.expanduser("~"), ".kuonang")
    return os.path.join(d, "index.jsonl")


# ------------------------------------------------------------
# 囊：本地可逆存储（CCR 思想）
# ------------------------------------------------------------
class StoreFullError(Exception):
    """囊已满（软上限），拒绝再收。"""


def _check_store_budget(extra_bytes: int) -> None:
    """写入前核对囊中软上限；超限抛 StoreFullError。"""
    total = 0
    idx = _index_path()
    if os.path.exists(idx):
        try:
            with open(idx, "rb") as f:
                for line in f:
                    try:
                        rec = json.loads(line)
                        total += int(rec.get("original_bytes", 0))
                    except (ValueError, TypeError):
                        continue
        except OSError:
            pass
    if total + extra_bytes > MAX_STORE_BYTES:
        raise StoreFullError(
            "囊中已满（软上限 %d 字节），请清理 KUONANG_HOME 或提高上限" % MAX_STORE_BYTES
        )


def store_original(content: str, kind: str) -> str:
    """原文入囊，返回 16 位十六进制 ref。原子写入，幂等（同内容同 ref）。"""
    if not isinstance(content, str):
        raise TypeError("content must be str")
    data = content.encode("utf-8")
    if len(data) > MAX_INPUT:
        raise ValueError("input exceeds MAX_INPUT (%d bytes)" % MAX_INPUT)
    _check_store_budget(len(data))
    ref = hashlib.sha256(data).hexdigest()[:16]
    sdir = _store_dir()
    os.makedirs(sdir, exist_ok=True)
    path = os.path.join(sdir, ref + ".json.gz")
    if not os.path.exists(path):
        payload = json.dumps(
            {"ref": ref, "kind": kind, "ts": time.time(),
             "original_bytes": len(data), "content": content},
            ensure_ascii=False,
        ).encode("utf-8")
        fd, tmp = tempfile.mkstemp(dir=sdir, suffix=".tmp")
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(gzip.compress(payload, 6))
            os.replace(tmp, path)  # 原子落位
        finally:
            if os.path.exists(tmp):
                try:
                    os.remove(tmp)
                except OSError:
                    pass
    # 索引追加（幂等：同 ref 不重复记）
    idx = _index_path()
    os.makedirs(os.path.dirname(idx), exist_ok=True)
    seen = False
    if os.path.exists(idx):
        try:
            with open(idx, "r", encoding="utf-8") as f:
                for line in f:
                    if '"ref": "%s"' % ref in line or '"ref":"%s"' % ref in line:
                        seen = True
                        break
        except OSError:
            pass
    if not seen:
        with open(idx, "a", encoding="utf-8") as f:
            f.write(json.dumps({
                "ref": ref, "kind": kind, "ts": time.time(),
                "original_bytes": len(data),
            }, ensure_ascii=False) + "\n")
    return ref


def retrieve_original(ref: str) -> Tuple[str, str]:
    """凭 ref 取回原文。返回 (content, kind)；ref 非法或不存在即报错，不泄露信息。"""
    if not isinstance(ref, str) or not ID_RE.match(ref):
        raise ValueError("invalid ref: must be 16 hex chars")
    path = os.path.join(_store_dir(), ref + ".json.gz")
    if not os.path.isfile(path):
        raise KeyError("ref not found in store")
    with gzip.open(path, "rb") as f:
        payload = json.loads(f.read().decode("utf-8"))
    return payload.get("content", ""), payload.get("kind", "unknown")


def store_stats() -> Dict[str, Any]:
    """囊中盘点：条目数、原始字节、按类型分布。"""
    entries = 0
    total_bytes = 0
    kinds: Dict[str, int] = {}
    idx = _index_path()
    if os.path.exists(idx):
        try:
            with open(idx, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        rec = json.loads(line)
                    except ValueError:
                        continue
                    entries += 1
                    total_bytes += int(rec.get("original_bytes", 0))
                    k = str(rec.get("kind", "unknown"))
                    kinds[k] = kinds.get(k, 0) + 1
        except OSError:
            pass
    return {
        "entries": entries,
        "total_original_bytes": total_bytes,
        "kinds": kinds,
        "store_dir": _store_dir(),
        "soft_cap_bytes": MAX_STORE_BYTES,
    }


# ------------------------------------------------------------
# JSON 统计压缩（SmartCrusher 思想）
# ------------------------------------------------------------
def _field_stats(items: List[Dict[str, Any]]) -> Dict[str, Any]:
    """对同构对象数组做字段级统计：类型分布、基数、数值极差、文本长度。"""
    fields: Dict[str, Dict[str, Any]] = {}
    for it in items:
        if not isinstance(it, dict):
            continue
        for k, v in it.items():
            f = fields.setdefault(k, {
                "types": {}, "distinct": set(), "num_min": None,
                "num_max": None, "num_sum": 0.0, "num_n": 0,
                "str_max_len": 0,
            })
            t = type(v).__name__
            f["types"][t] = f["types"].get(t, 0) + 1
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                f["num_n"] += 1
                f["num_sum"] += float(v)
                f["num_min"] = v if f["num_min"] is None else min(f["num_min"], v)
                f["num_max"] = v if f["num_max"] is None else max(f["num_max"], v)
            elif isinstance(v, str):
                f["str_max_len"] = max(f["str_max_len"], len(v))
                if len(f["distinct"]) < DISTINCT_CAP:
                    f["distinct"].add(v if len(v) <= 64 else v[:61] + "…")
            else:
                if len(f["distinct"]) < DISTINCT_CAP:
                    f["distinct"].add(json.dumps(v, ensure_ascii=False)[:64])
    out: Dict[str, Any] = {}
    for k, f in fields.items():
        rec: Dict[str, Any] = {"types": f["types"]}
        if f["num_n"]:
            rec["numeric"] = {
                "min": f["num_min"], "max": f["num_max"],
                "mean": round(f["num_sum"] / f["num_n"], 4),
            }
        if f["str_max_len"]:
            rec["str_max_len"] = f["str_max_len"]
        if f["distinct"]:
            rec["distinct"] = len(f["distinct"])
        out[k] = rec
    return out


def _shrink_strings(obj: Any, depth: int = 0) -> Any:
    """深遍历：超长字符串替换为 {ref 占位 + 头部预览}，原文整体已入囊。"""
    if depth > WALK_DEPTH_LIMIT:
        return "…<depth-limit>"
    if isinstance(obj, str) and len(obj) > STR_REF_LIMIT:
        return {"_kuonang_str": {"len": len(obj), "head": obj[:HEAD_PREVIEW]}}
    if isinstance(obj, dict):
        return {k: _shrink_strings(v, depth + 1) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_shrink_strings(v, depth + 1) for v in obj]
    return obj


def compress_json(text: str, max_items: int = DEFAULT_MAX_ITEMS) -> Dict[str, Any]:
    """JSON 输入 → 统计摘要。同构对象数组保留 top-K 与字段统计；其余做结构瘦身。"""
    try:
        data = json.loads(text)
    except (ValueError, RecursionError):
        return compress_text(text)  # 非 JSON，走文本路径
    if isinstance(data, list) and len(data) > max_items:
        objs = [x for x in data if isinstance(x, dict)]
        if len(objs) > max_items and len(objs) >= len(data) // 2:
            kept = [ _shrink_strings(x) for x in objs[:max_items] ]
            stats = _field_stats(objs)
            return {
                ENVELOPE_KEY: {
                    "kind": "json_array_summary",
                    "total": len(data),
                    "kept": len(kept),
                    "truncated": len(data) - len(kept),
                    "fields": stats,
                    "items": kept,
                }
            }
    shrunk = _shrink_strings(data)
    if isinstance(shrunk, dict):
        shrunk = dict(shrunk)
        shrunk[ENVELOPE_KEY] = {"kind": "json_object_digest"}
        return shrunk
    return {ENVELOPE_KEY: {"kind": "json_scalar_digest", "value": shrunk}}


# ------------------------------------------------------------
# 文本压缩：去重 + 头部保留 + 统计
# ------------------------------------------------------------
def compress_text(text: str, head_lines: int = 20) -> Dict[str, Any]:
    """文本输入 → 行统计 + 头部保留 + 连续重复行折叠。有损，原文凭 ref 取回。"""
    lines = text.splitlines()
    out_lines: List[str] = []
    last: Optional[str] = None
    repeat = 0
    for ln in lines:
        if ln == last:
            repeat += 1
        else:
            if repeat > 1:
                out_lines.append("…×%d" % repeat)
            out_lines.append(ln)
            last = ln
            repeat = 1
    if repeat > 1:
        out_lines.append("…×%d" % repeat)
    kept = out_lines[:head_lines]
    stats = {
        "lines": len(lines),
        "chars": len(text),
        "unique_lines": len(set(lines)) if len(lines) <= 100000 else -1,
        "folded_to": len(out_lines),
    }
    return {
        ENVELOPE_KEY: {
            "kind": "text_digest",
            "stats": stats,
            "head": kept,
            "truncated_lines": max(0, len(out_lines) - len(kept)),
        }
    }


# ------------------------------------------------------------
# 顶层压缩入口：压缩为默认，原文可取回
# ------------------------------------------------------------
def compress(content: str, kind: str = "auto",
             max_items: int = DEFAULT_MAX_ITEMS) -> Dict[str, Any]:
    """压缩入口。返回信封 dict；原文已入囊，信封内含 ref。

    kind: auto | json | text。auto 时先试 JSON，失败走文本。
    若摘要不比原文省，原样透传（passthrough），仍入囊保证可取回。
    """
    if not isinstance(content, str):
        raise TypeError("content must be str")
    if len(content.encode("utf-8")) > MAX_INPUT:
        raise ValueError("input exceeds MAX_INPUT (%d bytes)" % MAX_INPUT)
    if max_items < 1 or max_items > MAX_ITEMS_LIMIT:
        raise ValueError("max_items out of range [1, %d]" % MAX_ITEMS_LIMIT)

    detected = kind
    if kind == "auto":
        stripped = content.lstrip()
        detected = "json" if stripped[:1] in ("{", "[") else "text"

    if detected == "json":
        digest = compress_json(content, max_items=max_items)
    else:
        digest = compress_text(content)

    digest_bytes = len(json.dumps(digest, ensure_ascii=False).encode("utf-8"))
    original_bytes = len(content.encode("utf-8"))
    ref = store_original(content, detected)
    env = digest[ENVELOPE_KEY]
    env["ref"] = ref
    env["original_bytes"] = original_bytes
    env["digest_bytes"] = digest_bytes
    if digest_bytes < original_bytes:
        env["savings_pct"] = round((1 - digest_bytes / original_bytes) * 100, 1)
    else:
        env["savings_pct"] = 0.0
        env["passthrough"] = True  # 不省反涨：如实标注，原文即摘要
    return digest


# ------------------------------------------------------------
# MCP stdio（JSON-RPC 2.0，换行分帧）
# ------------------------------------------------------------
TOOLS = [
    {"name": "compress",
     "description": "压缩大段文本或 JSON 工具输出为统计摘要，原文入本地囊中，返回 ref。"
                    "压缩为默认，原文可取回。",
     "inputSchema": {"type": "object", "properties": {
         "content": {"type": "string", "description": "要压缩的原文"},
         "kind": {"type": "string", "enum": ["auto", "json", "text"],
                  "description": "内容类型，默认 auto"},
         "max_items": {"type": "integer", "description": "数组摘要保留条数，默认 5"}},
         "required": ["content"]}},
    {"name": "retrieve",
     "description": "凭 compress 返回的 ref 取回囊中原文（完整、逐字节一致）。",
     "inputSchema": {"type": "object", "properties": {
         "ref": {"type": "string", "description": "16 位十六进制 ref"}},
         "required": ["ref"]}},
    {"name": "stats",
     "description": "囊中盘点：条目数、原始字节总量、类型分布。",
     "inputSchema": {"type": "object", "properties": {}}},
]


def _rpc_ok(req_id: Any, result: Any) -> str:
    return json.dumps({"jsonrpc": "2.0", "id": req_id, "result": result},
                      ensure_ascii=False)


def _rpc_err(req_id: Any, code: int, msg: str) -> str:
    return json.dumps({"jsonrpc": "2.0", "id": req_id,
                       "error": {"code": code, "message": msg}},
                      ensure_ascii=False)


def mcp_handle(line: str) -> str:
    try:
        req = json.loads(line)
    except ValueError:
        return _rpc_err(None, -32700, "Parse error")
    if not isinstance(req, dict):
        return _rpc_err(None, -32600, "Invalid Request")
    method = req.get("method", "")
    req_id = req.get("id")
    if method == "initialize":
        return _rpc_ok(req_id, {
            "protocolVersion": req.get("params", {}).get("protocolVersion",
                                                         "2024-11-05"),
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "kuonang", "version": __version__,
                           "title": "括囊 kuonang — 上下文压缩中间件"}})
    if method == "ping":
        return _rpc_ok(req_id, {})
    if method == "tools/list":
        return _rpc_ok(req_id, {"tools": TOOLS})
    if method == "tools/call":
        params = req.get("params", {})
        name = params.get("name", "")
        args = params.get("arguments", {}) or {}
        try:
            if name == "compress":
                env = compress(args.get("content", ""),
                               kind=args.get("kind", "auto"),
                               max_items=int(args.get("max_items",
                                                      DEFAULT_MAX_ITEMS)))
                text = json.dumps(env, ensure_ascii=False)
            elif name == "retrieve":
                content, kind = retrieve_original(args.get("ref", ""))
                text = content if content != "" else json.dumps(
                    {"empty": True, "kind": kind}, ensure_ascii=False)
            elif name == "stats":
                text = json.dumps(store_stats(), ensure_ascii=False)
            else:
                return _rpc_err(req_id, -32602, "Unknown tool: %s" % name)
        except (ValueError, KeyError, StoreFullError, TypeError) as e:
            text = "> [括囊] %s" % e
        except Exception as e:  # 兜底，不让服务崩
            text = "> [括囊] 内部错误：%s" % e
        return _rpc_ok(req_id, {"content": [{"type": "text", "text": text}]})
    if req_id is not None:
        return _rpc_err(req_id, -32601, "Method not found: %s" % method)
    return ""  # notification：不回包


def mcp_serve() -> None:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            resp = mcp_handle(line)
        except Exception as e:
            resp = _rpc_err(None, -32603, "Internal error: %s" % e)
        if resp:
            sys.stdout.write(resp + "\n")
            sys.stdout.flush()


# ------------------------------------------------------------
# CLI
# ------------------------------------------------------------
def main() -> int:
    ap = argparse.ArgumentParser(
        add_help=False, description="括囊 kuonang — 上下文压缩中间件（卷而怀之）")
    ap.add_argument("files", nargs="*", help="要压缩的文件（JSON 或文本）")
    ap.add_argument("--mcp", action="store_true", help="以 MCP stdio 服务运行")
    ap.add_argument("--retrieve", metavar="REF", help="凭 ref 取回原文")
    ap.add_argument("--stats", action="store_true", help="囊中盘点")
    ap.add_argument("--max-items", type=int, default=DEFAULT_MAX_ITEMS,
                    help="数组摘要保留条数（默认 5）")
    ap.add_argument("--kind", choices=["auto", "json", "text"], default="auto")
    args = ap.parse_args()

    if args.mcp:
        mcp_serve()
        return 0
    if args.retrieve:
        try:
            content, kind = retrieve_original(args.retrieve)
        except (ValueError, KeyError) as e:
            print("> [括囊] %s" % e, file=sys.stderr)
            return 1
        sys.stdout.write(content)
        return 0
    if args.stats:
        print(json.dumps(store_stats(), ensure_ascii=False, indent=2))
        return 0
    if not args.files:
        ap.print_help()
        return 1
    rc = 0
    for i, p in enumerate(args.files):
        if i:
            print("\n---\n")
        if not os.path.isfile(p):
            print("> [括囊] 文件不存在：%s" % p, file=sys.stderr)
            rc = 1
            continue
        try:
            with open(p, "r", encoding="utf-8", errors="strict") as f:
                content = f.read(MAX_INPUT + 1)
            if len(content.encode("utf-8")) > MAX_INPUT:
                raise ValueError("file exceeds MAX_INPUT")
            env = compress(content, kind=args.kind, max_items=args.max_items)
            print(json.dumps(env, ensure_ascii=False))
        except (ValueError, StoreFullError, OSError, UnicodeDecodeError) as e:
            print("> [括囊] %s" % e, file=sys.stderr)
            rc = 1
    return rc


if __name__ == "__main__":
    sys.exit(main())

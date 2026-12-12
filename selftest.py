#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""括囊 kuonang 红蓝自攻测试。

蓝方：功能对齐（压缩、可逆、统计、MCP 协议）。
红方：攻击面（ref 注入、路径穿越、超大输入、畸形输入、深度炸弹、并发原子性）。

用法：python3 selftest.py   （全过退出 0，任何一项失败退出 1）
"""
import gzip
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import kuonang  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(("  ✓ " if cond else "  ✗ ") + name + ((" — " + detail) if detail and not cond else ""))


def rpc(method, params=None, req_id=1):
    req = {"jsonrpc": "2.0", "id": req_id, "method": method}
    if params is not None:
        req["params"] = params
    return json.loads(kuonang.mcp_handle(json.dumps(req, ensure_ascii=False)))


def rpc_call(tool, arguments, req_id=1):
    return rpc("tools/call", {"name": tool, "arguments": arguments}, req_id)


def main():
    tmp = tempfile.mkdtemp(prefix="kuonang-selftest-")
    os.environ["KUONANG_HOME"] = tmp
    print("== 蓝方：功能对齐 ==")

    # 1. 数组摘要：total/kept/truncated 正确，有节省
    big = json.dumps([{"id": i, "name": "item%d" % i, "score": i * 1.5,
                       "tag": ["a", "b", "c"][i % 3]} for i in range(200)],
                     ensure_ascii=False)
    env = kuonang.compress(big)
    e = env["_kuonang"]
    check("数组摘要 kind 正确", e["kind"] == "json_array_summary", e["kind"])
    check("total=200 kept=5", e["total"] == 200 and e["kept"] == 5)
    check("truncated=195", e["truncated"] == 195)
    check("有节省（>50%）", e["savings_pct"] > 50, str(e["savings_pct"]))
    check("字段统计含 score 数值极差",
          "numeric" in e["fields"].get("score", {}))
    check("字段统计含 tag 基数", e["fields"].get("tag", {}).get("distinct") == 3)

    # 2. 可逆：retrieve 逐字节一致
    ref = e["ref"]
    back, kind = kuonang.retrieve_original(ref)
    check("retrieve 逐字节一致", back == big)
    check("kind 记录为 json", kind == "json")

    # 3. 文本路径：连续重复折叠
    text = "头行\n" + ("重复行\n" * 50) + "尾行\n"
    tenv = kuonang.compress(text, kind="text")
    te = tenv["_kuonang"]
    check("文本 kind 正确", te["kind"] == "text_digest")
    check("重复行折叠出现", any(l.startswith("…×") for l in te["head"]))
    check("文本行数统计=52", te["stats"]["lines"] == 52, str(te["stats"]))

    # 4. auto 探测：JSON 串走 json，散文走 text
    check("auto 探测 JSON", kuonang.compress('{"a":1}')["_kuonang"]["kind"]
          in ("json_object_digest", "json_array_summary", "json_scalar_digest"))
    check("auto 探测散文", kuonang.compress("这是一段散文，不是 JSON。")["_kuonang"]["kind"]
          == "text_digest")

    # 5. 超长字符串瘦身
    long_str = json.dumps({"note": "x" * 5000, "n": 1})
    lenv = kuonang.compress(long_str)
    check("超长字符串被瘦身", "_kuonang_str" in json.dumps(lenv, ensure_ascii=False))

    # 6. 不省反涨 → passthrough 如实标注
    tiny = "hi"
    penv = kuonang.compress(tiny)
    check("小输入 passthrough 如实标注", penv["_kuonang"].get("passthrough") is True)

    # 7. stats 盘点
    st = kuonang.store_stats()
    check("stats 条目数≥6", st["entries"] >= 6, str(st["entries"]))
    check("stats 含类型分布", "json" in st["kinds"] and "text" in st["kinds"])

    # 8. MCP 协议
    r = rpc("initialize", {"protocolVersion": "2024-11-05"})
    check("initialize 握手", r["result"]["serverInfo"]["name"] == "kuonang")
    check("ping", rpc("ping")["result"] == {})
    tl = rpc("tools/list")
    names = [t["name"] for t in tl["result"]["tools"]]
    check("tools/list 三工具", names == ["compress", "retrieve", "stats"], str(names))
    c = rpc_call("compress", {"content": big})
    ctext = c["result"]["content"][0]["text"]
    check("MCP compress 返回 ref", json.loads(ctext)["_kuonang"]["ref"] == ref)
    r2 = rpc_call("retrieve", {"ref": ref})
    check("MCP retrieve 取回原文", r2["result"]["content"][0]["text"] == big)
    s = rpc_call("stats", {})
    check("MCP stats 可调", "entries" in json.loads(s["result"]["content"][0]["text"]))
    check("未知工具报 -32602",
          rpc_call("nope", {})["error"]["code"] == -32602)
    check("畸形 JSON 报 -32700",
          json.loads(kuonang.mcp_handle("{bad json"))["error"]["code"] == -32700)
    check("notification 不回包", kuonang.mcp_handle(
        json.dumps({"jsonrpc": "2.0", "method": "notify"})) == "")

    print("== 红方：攻击面 ==")

    # 9. ref 注入与路径穿越
    for bad in ["../etc/passwd", "a" * 17, "", "abcd", "../../KUONANG",
                "0123456789abcdefg", "%2e%2e%2f", "0123456789ABCDEF"]:
        try:
            kuonang.retrieve_original(bad)
            check("ref 拒绝 %r" % bad[:20], False)
        except ValueError:
            check("ref 拒绝 %r" % bad[:20], True)
        except KeyError:
            check("ref 拒绝 %r（不存在）" % bad[:20], ID_RE.match(bad) is not None)

    # 10. 超大输入拒绝
    try:
        kuonang.compress("x" * (kuonang.MAX_INPUT + 1))
        check("超大输入拒绝", False)
    except ValueError:
        check("超大输入拒绝", True)

    # 11. max_items 越界
    for bad in [0, -1, 101, 10 ** 9]:
        try:
            kuonang.compress(big, max_items=bad)
            check("max_items=%d 拒绝" % bad, False)
        except ValueError:
            check("max_items=%d 拒绝" % bad, True)

    # 12. 畸形输入不崩
    for bad in ["", "   ", "{", "[1,2,", "null", "123", "中文散文",
                "\x00\x01binary", "{\"a\":", "[]" * 3]:
        try:
            kuonang.compress(bad)
            check("畸形输入不崩 %r" % bad[:12], True)
        except Exception as ex:
            check("畸形输入不崩 %r" % bad[:12], False, repr(ex))

    # 13. 深度炸弹（递归深度护栏）
    bomb = "[" * 5000 + "]" * 5000
    try:
        kuonang.compress(bomb)
        check("深度炸弹不崩", True)
    except RecursionError:
        check("深度炸弹不崩", False, "RecursionError escaped")
    except Exception:
        check("深度炸弹不崩", True)  # json.loads 自身拒绝也算防住

    # 14. 高基数字段不撑爆（distinct 封顶）
    hb = json.dumps([{"k": "v%d" % i} for i in range(5000)])
    hbenv = kuonang.compress(hb)
    check("高基数 distinct 封顶",
          hbenv["_kuonang"]["fields"]["k"]["distinct"] <= kuonang.DISTINCT_CAP)

    # 15. 囊满软上限
    old_cap = kuonang.MAX_STORE_BYTES
    kuonang.MAX_STORE_BYTES = 10
    try:
        kuonang.compress("y" * 100)
        check("囊满拒绝写入", False)
    except kuonang.StoreFullError:
        check("囊满拒绝写入", True)
    finally:
        kuonang.MAX_STORE_BYTES = old_cap

    # 16. 存储文件原子性：无 .tmp 残留，gzip 可解
    sdir = kuonang._store_dir()
    leftovers = [f for f in os.listdir(sdir) if f.endswith(".tmp")]
    check("无 .tmp 残留", not leftovers, str(leftovers))
    one = [f for f in os.listdir(sdir) if f.endswith(".json.gz")][0]
    with gzip.open(os.path.join(sdir, one), "rb") as f:
        json.loads(f.read().decode("utf-8"))
    check("存储文件 gzip+JSON 完整", True)

    # 17. CLI 冒烟：compress / retrieve / stats / 退出码
    src = os.path.join(tmp, "in.json")
    with open(src, "w", encoding="utf-8") as f:
        f.write(big)
    p = subprocess.run([sys.executable, os.path.join(HERE, "kuonang.py"), src],
                       capture_output=True, text=True,
                       env=dict(os.environ, KUONANG_HOME=tmp))
    check("CLI 压缩退出 0", p.returncode == 0, p.stderr[:200])
    cli_env = json.loads(p.stdout)
    check("CLI 输出含 ref", "_kuonang" in cli_env and cli_env["_kuonang"]["ref"])
    p2 = subprocess.run([sys.executable, os.path.join(HERE, "kuonang.py"),
                         "--retrieve", cli_env["_kuonang"]["ref"]],
                        capture_output=True, text=True,
                        env=dict(os.environ, KUONANG_HOME=tmp))
    check("CLI retrieve 逐字节一致", p2.stdout == big)
    p3 = subprocess.run([sys.executable, os.path.join(HERE, "kuonang.py"),
                         "--retrieve", "../../etc/passwd"],
                        capture_output=True, text=True,
                        env=dict(os.environ, KUONANG_HOME=tmp))
    check("CLI 恶意 ref 退出 1", p3.returncode == 1)
    p4 = subprocess.run([sys.executable, os.path.join(HERE, "kuonang.py"),
                         "--stats"], capture_output=True, text=True,
                        env=dict(os.environ, KUONANG_HOME=tmp))
    check("CLI stats 退出 0", p4.returncode == 0 and "entries" in p4.stdout)

    # 18. 幂等：同内容同 ref，索引不重复
    r1 = kuonang.store_original("幂等测试", "text")
    r1b = kuonang.store_original("幂等测试", "text")
    idx_lines = [l for l in open(kuonang._index_path(), encoding="utf-8")
                 if "幂等测试" in l or r1 in l]
    check("同内容同 ref", r1 == r1b)
    check("索引不重复", len(idx_lines) == 1, str(len(idx_lines)))

    print("\n结果：%d 过 / %d 败" % (len(PASS), len(FAIL)))
    if FAIL:
        print("失败项：", FAIL)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

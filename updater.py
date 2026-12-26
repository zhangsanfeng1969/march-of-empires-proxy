import argparse
import sys

import core


def main():
    parser = argparse.ArgumentParser(description="March of Empires 专用代理 - 节点更新器")
    parser.add_argument("--update", action="store_true", help="抓取节点、测速并写入 nodes.yaml")
    parser.add_argument("--status", action="store_true", help="查看上次更新状态")
    args = parser.parse_args()

    if args.status:
        state = core.load_state()
        print("上次更新:", state.get("last_update") or "从未")
        print("当前节点:", state.get("selected_node") or "-")
        print("节点数量:", len(core.load_nodes()))
        return 0

    if args.update:
        def progress(msg):
            print(msg, flush=True)
        result = core.update_nodes(progress)
        return 0 if result else 1

    parser.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())

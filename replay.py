"""Offline, one-shot replay with no automatic session discovery."""
import argparse
import json
import sys
import time

from reader import Reader


def display(value):
    if isinstance(value, dict):
        return {k: display(v) for k, v in value.items()}
    if isinstance(value, list):
        return [display(v) for v in value]
    return "未知" if value is None else value


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="离线回放单个会话的统计记录")
    parser.add_argument("file")
    parser.add_argument("--thread-id", required=True)
    args = parser.parse_args()
    try:
        reader = Reader(args.file, args.thread_id)
        reader.poll()
    except OSError:
        parser.error("暂停，文件不可读")
    except ValueError:
        parser.error("绑定失败，请核对会话 ID、文件名和日志记录")
    report = reader.session.snapshot(time.time())
    report.update({"坏行": reader.bad, "残行待补齐": bool(reader.pending)})
    print(json.dumps(display(report), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

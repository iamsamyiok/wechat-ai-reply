import argparse, logging
from .presentation.app import App

def main():
    ap = argparse.ArgumentParser(description="微信 AI 回复建议助手（不自动发送）")
    ap.add_argument("--demo", action="store_true", help="演示模式：模拟消息源（非真实微信）")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    raise SystemExit(App(demo=args.demo).run())

if __name__ == "__main__":
    main()

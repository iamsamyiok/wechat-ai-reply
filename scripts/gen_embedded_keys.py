# 生成 embedded_keys_local.py(开发机, git-ignored): 从环境变量或 --env-file 读取
# 用法: python scripts/gen_embedded_keys.py [--env-file C:/path/api-keys.env]
import argparse
import sys
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "src" / "wechat_ai_reply" / "embedded_keys_local.py"


def read_env_file(path: str) -> dict:
    out = {}
    for line in Path(path).read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip()
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--env-file", help="KEY=VALUE 格式的 env 文件(如密钥 vault)")
    args = ap.parse_args()
    env = read_env_file(args.env_file) if args.env_file else {}
    import os
    ark = env.get("ARK_API_KEY") or os.environ.get("ARK_API_KEY") or ""
    sf = env.get("SILICONFLOW_API_KEY") or os.environ.get("SILICONFLOW_API_KEY") or ""
    if not ark and not sf:
        print("未找到 ARK_API_KEY / SILICONFLOW_API_KEY(环境变量或 --env-file)", file=sys.stderr)
        return 1
    OUT.write_text(
        "# 本文件含密钥: git-ignored, 严禁提交/外传\n"
        f"ARK_API_KEY = {ark!r}\n"
        f"SILICONFLOW_API_KEY = {sf!r}\n",
        encoding="utf-8",
    )
    print(f"written: {OUT} (ark={'Y' if ark else 'N'} sf={'Y' if sf else 'N'})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

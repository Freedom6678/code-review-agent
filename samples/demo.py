"""故意埋了问题的样例文件，用于观察静态分析器的原始输出。

这不是"写错了"，是**刻意留下**的 7 个问题，请先不要修复它。

埋下的问题清单：
  ① 硬编码密码        DB_PASSWORD = "admin123"
  ② 可变默认参数      def load_config(path, cache={})
  ③ subprocess 注入   subprocess.run(cmd, shell=True)
  ④ 未使用变量        unused = 42
  ⑤ 行太长            API_BASE = "..."（超过 88 字符）
  ⑥ 裸 except         except:
  ⑦ 未定义名称        print(undefined_name)
另有：未使用的 import（os、sys）
"""

import json
import os  # ①-1 未使用
import sys  # ①-2 未使用

DB_PASSWORD = "admin123"  # ① 硬编码密码
API_BASE = "http://example.com/api/v1/users/endpoint/with/a/very/long/path/that/exceeds/eighty/eight"  # ⑤ 行太长


def load_config(path, cache={}):  # ② 可变默认参数
    f = open(path)
    data = json.load(f)
    return data


def run(cmd):
    import subprocess

    subprocess.run(cmd, shell=True)  # ③ shell=True 有注入风险


def main():
    cfg = load_config("config.json")
    unused = 42  # ④ 未使用变量
    try:
        print(cfg["host"])
    except:  # ⑥ 裸 except，会吞掉 KeyboardInterrupt
        pass
    print(undefined_name)  # ⑦ 未定义名称


if __name__ == "__main__":
    main()

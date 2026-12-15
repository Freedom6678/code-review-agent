# 120 条告警标注（AI 预标注，待人工复核）

基准：先判事实（成立/不成立/缺上下文），再判价值（值得改/不值得改）。
`判错`=工具理解错了；`无用`=说对了但不值得改；`不确定`=信息不够。

| # | 工具/规则 | 位置 | 标注 | note | 理由 |
|---|---|---|---|---|---|
| 0 | ruff/B905 | rich/text.py:768 | 假 | 判错 | zip(spans, spans[1:]) 相邻对惯用法，加 strict 会 ValueError |
| 1 | ruff/B019 | rich/color.py:512 | 假 | 判错 | maxsize 有界，Color 实例轻量，不会无限增长 |
| 2 | ruff/B905 | jsonschema/benchmarks/nested_schemas.py:37 | 假 | 判错 | range 与无限 cycle 配对，取最短序列是设计 |
| 3 | pylint/C0114 | rich/_unicode_data/unicode12-0-0.py:1 | 假 | 无用 | 自动生成文件，无模块 docstring 属正常 |
| 4 | ruff/E501 | rich/logging.py:50 | 假 | 无用 | docstring 行长，富文本无实质影响 |
| 5 | pylint/R1705 | httpx/_client.py:242 | 真 |  | 多余 else 可清理，轻量重构 |
| 6 | pylint/C0116 | jsonschema/tests/test_utils.py:126 | 假 | 无用 | 测试函数无名 docstring 正常 |
| 7 | bandit/B101 | jsonschema/benchmarks/const_vs_enum.py:22 | 假 | 判错 | benchmark 用 assert 自检数据，合法 |
| 8 | bandit/B101 | rich/markdown.py:326 | 假 | 判错 | 内部不变量断言，类型已由枚举约束 |
| 9 | ruff/PLC0415 | httpx/_transports/default.py:235 | 假 | 无用 | 函数内延迟导入，挪顶部会循环导入 |
| 10 | bandit/B310 | jsonschema/validators.py:113 | 真 |  | uri 来自外部 schema $ref，代码自己警告是安全问题 |
| 11 | bandit/B101 | httpx/_urlparse.py:290 | 假 | 判错 | 正则匹配后不变量，assert 合适 |
| 12 | pylint/W4906 | httpx/_models.py:132 | 真 |  | AnyStr 已废弃，未来会失效，需迁移 |
| 13 | bandit/B101 | rich/_win32_console.py:565 | 假 | 判错 | 内部前置条件断言 |
| 14 | pylint/R0913 | httpx/_api.py:124 | 假 | 无用 | 公共 API 便利参数，无法拆分 |
| 15 | pylint/R0902 | rich/progress.py:1061 | 假 | 无用 | 大型类固有状态，拆不动 |
| 16 | bandit/B101 | rich/console.py:2268 | 假 | 判错 | 编程错误前置断言，rich 惯例 |
| 17 | ruff/PLR0917 | jsonschema/exceptions.py:55 | 假 | 无用 | 异常类构造参数多，随协议 |
| 18 | pylint/R1735 | jsonschema/tests/test_cli.py:321 | 假 | 无用 | 测试里 dict(...) 写法无关紧要 |
| 19 | ruff/PLR2004 | rich/cells.py:58 | 假 | 无用 | 字符宽度判断的 ASCII 阈值，常量意义不大 |
| 20 | ruff/E402 | rich/_win32_console.py:18 | 假 | 判错 | 条件导入前有平台检查，挪顶部会破坏意图 |
| 21 | ruff/B019 | rich/palette.py:44 | 假 | 判错 | 有界缓存，无内存泄漏 |
| 22 | ruff/PLR2004 | jsonschema/tests/test_types.py:18 | 假 | 判错 | 函数名即 equals_2，2 是语义本体 |
| 23 | ruff/F401 | rich/screen.py:14 | 真 |  | TYPE_CHECKING 里未使用的导入，删掉即可 |
| 24 | bandit/B101 | httpx/_transports/asgi.py:183 | 假 | 判错 | 变量窄化断言 |
| 25 | ruff/SIM105 | rich/pretty.py:103 | 假 | 无用 | 有注释说明为何忽略异常，改 suppress 收益低 |
| 26 | bandit/B101 | rich/markdown.py:632 | 假 | 判错 | 内部不变量断言 |
| 27 | semgrep/python.lang.security.insecure-hash-algorithms.insecure-hash-algorithm-sha1 | httpx/_auth.py:309 | 假 | 判错 | 仅生成 nonce，非抗碰撞用途，且混入 os.urandom |
| 28 | ruff/PLC0207 | httpx/_utils.py:231 | 假 | 无用 | split 无 maxsplit 的微优化 |
| 29 | ruff/PLC0415 | rich/__init__.py:46 | 假 | 判错 | 避免循环导入的延迟导入 |
| 30 | ruff/F405 | httpx/__init__.py:54 | 假 | 判错 | httpx/__init__ 依赖星号重导出，属正常模式 |
| 31 | ruff/F405 | httpx/__init__.py:69 | 假 | 判错 | 同上，星号重导出 |
| 32 | bandit/B603 | jsonschema/tests/test_cli.py:900 | 假 | 判错 | 测试里调用自身 CLI，参数写死 |
| 33 | pylint/R0801 | httpx/_utils.py:1 | 假 | 无用 | 两个 API 模块有对称实现，非重复代码 |
| 34 | ruff/B028 | httpx/_urls.py:408 | 真 |  | deprecation 警告应指向调用方，stacklevel=2 更合适 |
| 35 | bandit/B101 | rich/segment.py:168 | 假 | 判错 | 内部前置条件断言 |
| 36 | bandit/B101 | httpx/_transports/default.py:378 | 假 | 判错 | 类型窄化断言 |
| 37 | ruff/C901 | rich/panel.py:141 | 假 | 无用 | 渲染逻辑本就有分支，拆分收益低 |
| 38 | pylint/R0913 | httpx/_api.py:364 | 假 | 无用 | 公共 API 参数 |
| 39 | bandit/B101 | rich/color.py:504 | 假 | 判错 | 类型窄化断言 |
| 40 | ruff/B905 | rich/columns.py:113 | 真 |  | 等长两个列表（同一来源），strict=True 无害 |
| 41 | pylint/C0116 | jsonschema/tests/test_exceptions.py:731 | 假 | 无用 | 测试函数无 docstring 正常 |
| 42 | pylint/C0116 | jsonschema/tests/test_jsonschema_test_suite.py:29 | 假 | 无用 | 同上 |
| 43 | ruff/B019 | rich/progress_bar.py:69 | 假 | 判错 | 有界缓存，无泄漏 |
| 44 | ruff/F405 | httpx/__init__.py:56 | 假 | 判错 | 星号重导出，正常模式 |
| 45 | pylint/W0621 | jsonschema/_keywords.py:337 | 假 | 无用 | JSON Schema 关键字命名要求，无法改名 |
| 46 | bandit/B101 | rich/_pick.py:13 | 假 | 判错 | 前置条件断言 |
| 47 | bandit/B101 | httpx/_decoders.py:181 | 假 | 判错 | 可选依赖的窄化断言 |
| 48 | pylint/C0116 | jsonschema/tests/test_validators.py:408 | 假 | 无用 | 测试函数无 docstring 正常 |
| 49 | ruff/B905 | jsonschema/_legacy_keywords.py:129 | 假 | 判错 | items 可短于数组，截断是语义 |
| 50 | ruff/PLW2901 | jsonschema/validators.py:1167 | 假 | 无用 | 有意用循环变量做规范化赋值，可读性略差 |
| 51 | ruff/B905 | rich/table.py:541 | 真 |  | 等长构造 |
| 52 | ruff/B905 | jsonschema/tests/test_exceptions.py:649 | 假 | 无用 | 测试数据，等长且无意义 |
| 53 | ruff/E501 | rich/progress.py:453 | 假 | 无用 | docstring 行长 |
| 54 | ruff/PLW2901 | rich/console.py:1557 | 假 | 无用 | 有意赋值，可读性略差 |
| 55 | ruff/PLC0415 | jsonschema/tests/test_deprecations.py:379 | 假 | 判错 | 测试内故意延迟导入触发告警 |
| 56 | pylint/R1705 | httpx/_models.py:621 | 真 |  | 多余 else 可清理 |
| 57 | bandit/B101 | rich/pretty.py:516 | 假 | 判错 | 类型窄化断言 |
| 58 | pylint/W0621 | jsonschema/_legacy_keywords.py:233 | 假 | 无用 | JSON Schema 关键字命名 |
| 59 | pylint/C0115 | httpx/_transports/mock.py:15 | 真 |  | 公共类缺 docstring，可补 |
| 60 | ruff/PLR0912 | httpx/_urlparse.py:213 | 假 | 无用 | URL 解析本就分支多 |
| 61 | ruff/E501 | rich/_export_format.py:29 | 假 | 无用 | 模板字符串里的 CSS，行长无意义 |
| 62 | bandit/B101 | httpx/_transports/asgi.py:103 | 假 | 判错 | 类型窄化断言 |
| 63 | pylint/C0116 | jsonschema/tests/test_validators.py:2205 | 假 | 无用 | 测试函数无 docstring |
| 64 | pylint/E0401 | jsonschema/benchmarks/useless_applicator_schemas.py:8 | 假 | 判错 | benchmark 可选依赖，环境里没装 |
| 65 | ruff/B028 | rich/live.py:260 | 真 |  | 警告应指向调用方 |
| 66 | ruff/E501 | rich/__init__.py:146 | 假 | 无用 | docstring 行长 |
| 67 | pylint/C0103 | rich/_win32_console.py:299 | 假 | 无用 | ctypes 包装 Win32 API，名字必须一致 |
| 68 | ruff/PLC0415 | rich/text.py:236 | 假 | 判错 | 延迟导入避免循环 |
| 69 | ruff/B018 | rich/pretty.py:959 | 假 | 无用 | demo 里故意抛异常演示 broken repr |
| 70 | ruff/PLC0415 | rich/containers.py:127 | 假 | 判错 | 延迟导入避免循环 |
| 71 | bandit/B101 | rich/_ratio.py:123 | 假 | 判错 | 前置条件断言 |
| 72 | ruff/B905 | rich/table.py:876 | 真 |  | 等长构造 |
| 73 | pylint/R0913 | rich/_log_render.py:32 | 假 | 无用 | 接口参数多 |
| 74 | bandit/B101 | httpx/_transports/wsgi.py:139 | 假 | 判错 | 变量窄化断言 |
| 75 | bandit/B101 | rich/color.py:557 | 假 | 判错 | 类型窄化断言 |
| 76 | pylint/C0116 | httpx/_decoders.py:299 | 假 | 无用 | 方法用途明显，docstring 非必需 |
| 77 | ruff/PLW2901 | rich/jupyter.py:70 | 假 | 无用 | 有意规范化赋值 |
| 78 | pylint/W0212 | rich/style.py:743 | 假 | 判错 | 同类内部访问私有字段，性能优化 |
| 79 | ruff/B904 | rich/emoji.py:48 | 真 |  | except 中 raise 未链式，可加 from None |
| 80 | pylint/W0621 | rich/markup.py:107 | 假 | 无用 | 参数名与全局函数同名，API 需要 |
| 81 | pylint/R0913 | rich/progress.py:306 | 假 | 无用 | 便利函数参数多 |
| 82 | ruff/B905 | rich/table.py:571 | 真 |  | 等长构造 |
| 83 | pylint/R1705 | httpx/_utils.py:51 | 真 |  | 多余 elif 可改成 if |
| 84 | bandit/B101 | httpx/_config.py:99 | 假 | 判错 | 类型窄化断言 |
| 85 | ruff/C901 | rich/syntax.py:652 | 假 | 无用 | 语法高亮逻辑复杂，拆分收益低 |
| 86 | ruff/S311 | rich/live.py:384 | 假 | 判错 | 示例里随机数，非密码学用途 |
| 87 | pylint/R1708 | httpx/_auth.py:75 | 假 | 判错 | 代码里没有 raise StopIteration，规则误报 |
| 88 | ruff/B905 | rich/layout.py:136 | 真 |  | 等长构造 |
| 89 | pylint/E0611 | jsonschema/tests/test_deprecations.py:78 | 假 | 判错 | FormatError 通过模块 __getattr__ 动态导出，pylint 看不到 |
| 90 | pylint/W1515 | jsonschema/tests/_suite.py:264 | 假 | 无用 | 环境变量门控的调试钩子，测试里用 |
| 91 | ruff/PLR0912 | rich/ansi.py:138 | 假 | 无用 | 终端转义解析分支多 |
| 92 | ruff/PLR0913 | httpx/_api.py:364 | 假 | 无用 | 公共 API 参数 |
| 93 | pylint/C0103 | jsonschema/_keywords.py:257 | 假 | 无用 | JSON Schema 关键字命名要求 |
| 94 | bandit/B101 | httpx/_config.py:97 | 假 | 判错 | 类型窄化断言 |
| 95 | pylint/E0401 | jsonschema/tests/fuzz_validate.py:49 | 假 | 判错 | fuzz 可选依赖未安装 |
| 96 | ruff/B905 | rich/columns.py:91 | 真 |  | 等长构造 |
| 97 | ruff/B905 | rich/_ratio.py:96 | 真 |  | 等长构造 |
| 98 | ruff/B905 | rich/_ratio.py:49 | 真 |  | 等长构造 |
| 99 | pylint/C0116 | jsonschema/tests/test_validators.py:2296 | 假 | 无用 | 测试函数无 docstring |
| 100 | pylint/W0613 | jsonschema/_keywords.py:282 | 假 | 判错 | 验证器协议要求签名含 schema，不能删 |
| 101 | bandit/B101 | httpx/_models.py:473 | 假 | 判错 | 类型窄化断言 |
| 102 | pylint/W1514 | jsonschema/tests/test_cli.py:698 | 假 | 无用 | 测试写纯 ASCII JSON，无实际影响 |
| 103 | ruff/E501 | rich/prompt.py:16 | 假 | 无用 | docstring 行长 |
| 104 | ruff/PLR0912 | jsonschema/_utils.py:184 | 假 | 无用 | JSON Schema 关键字多，分支多 |
| 105 | pylint/W0621 | rich/markdown.py:398 | 假 | 无用 | 协议参数名，API 需要 |
| 106 | bandit/B113 | jsonschema/validators.py:1225 | 真 |  | 远程 $ref 拉取无超时，会挂起，属真问题 |
| 107 | pylint/C0116 | jsonschema/cli.py:124 | 假 | 无用 | 内部 formatter 方法，用途明显 |
| 108 | bandit/B403 | rich/style.py:5 | 假 | 判错 | pickle 只序列化内部 meta 数据，非不可信输入 |
| 109 | ruff/PLR0913 | httpx/_client.py:1454 | 假 | 无用 | 内部方法参数多 |
| 110 | bandit/B311 | rich/live.py:381 | 假 | 判错 | 示例随机数，非密码学用途 |
| 111 | pylint/W0621 | rich/syntax.py:644 | 假 | 无用 | 协议参数名 |
| 112 | ruff/PLR0913 | httpx/_client.py:1875 | 假 | 无用 | 公共 API 参数 |
| 113 | ruff/B019 | rich/style.py:648 | 假 | 判错 | 有界缓存 |
| 114 | bandit/B101 | httpx/_urls.py:427 | 假 | 判错 | API 误用断言 |
| 115 | ruff/PLR0913 | rich/text.py:260 | 假 | 无用 | 便利方法参数多 |
| 116 | ruff/B018 | rich/console.py:508 | 假 | 判错 | 用裸名触发 NameError 来探测 IPython，惯例 |
| 117 | pylint/W0621 | rich/prompt.py:102 | 假 | 无用 | 参数名与全局 password 函数同名，API 需要 |
| 118 | pylint/R1705 | httpx/_content.py:209 | 真 |  | 多余 elif 可改 if |
| 119 | bandit/B101 | rich/_unicode_data/__init__.py:92 | 假 | 判错 | 仅类型检查期断言，运行时不执行 |

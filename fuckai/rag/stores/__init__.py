# -*- coding: utf-8 -*-
"""向量库适配器包。

每个适配器是一个模块，导出 Store 类，实现 base.VectorStore 协议。
SDK 的 import 一律放在模块内部（而非类定义处的顶层），
这样「某个 SDK 没装」只影响该适配器，不会让整个程序启动失败。
"""

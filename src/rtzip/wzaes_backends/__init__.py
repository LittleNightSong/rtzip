"""可选的 WinZip AES 解密后端。

这些模块把第三方密码学库适配成 :mod:`rtzip.zipcore.aes256_support` 需要的
``PBKDF2-HMAC-SHA1`` 函数和 AES-CTR 解密器。使用前需要导入对应模块并调用
其 ``install()``：

* :mod:`rtzip.wzaes_backends.pycryptodome_impl`：推荐，性能较好。
* :mod:`rtzip.wzaes_backends.tgcrypto_c_lectr_impl`：基于 ``tgcrypto-lectr``。
* :mod:`rtzip.wzaes_backends.cryptography_impl`：已弃用，仅作兼容。

本包不自动导入任何后端，避免在未安装对应依赖时影响主包导入。
"""

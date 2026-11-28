"""运行时上下文与配置合并。

:class:`Context` 保存解密密码、扫描参数和读取校验选项。它支持通过 ``|``
运算符合并，也允许把未声明的配置放入 ``extras``，便于扩展。
"""

import dataclasses


def _merge(ctx: 'Context', other: 'Context') -> 'Context':
    """把两个上下文合并为一个新对象。

    合并规则：

    * 只有右侧对象**显式设置过**的字段才会覆盖左侧对象的值；
    * ``extras`` 做浅合并，同名键以右侧对象为准；
    * 原始对象不会被修改。

    :param ctx: 左侧上下文。
    :param other: 右侧上下文，优先级更高。
    :return: 合并后的新 :class:`Context` 对象。
    """
    dct = {}

    for f in dataclasses.fields(Context):
        if f.name == 'extras':
            continue

        if f.name in other._modifiers:
            dct[f.name] = getattr(other, f.name)

    dct['extras'] = dict(ctx.extras)
    dct['extras'].update(other.extras)

    return dataclasses.replace(ctx, **dct)


@dataclasses.dataclass(slots=True, kw_only=True)
class Context:
    """一次或多次 ZIP 读取操作所使用的上下文配置。

    所有字段都有默认值，因此可以无参数创建。字段既可以在构造时传入，也可
    在创建后赋值；赋值会被记录为“显式修改”，从而参与 ``|`` 合并。

    未在类中声明的属性不会被拒绝，而是写入 :attr:`extras` 字典；读取未知
    属性时也会优先从 :attr:`extras` 查找。这一机制用于承载第三方扩展配置。

    :ivar pwd: 解密加密条目时使用的密码，必须是 ``bytes``；未加密文件可
        保持为 ``None``。
    :ivar eocd_scan_initial_chunk_size: 预留：扫描 EOCD 时首次从文件尾部读取
        的分块大小；当前高层 API 尚未接入。
    :ivar eocd_scan_max_retry: 预留：扫描 EOCD 时允许的最大尝试次数。
    :ivar eocd_scan_rechunk_factor: 预留：每次扩大扫描分块时使用的系数。
    :ivar eocd_scan_use_cache: 预留：是否复用实例上已经取得的 EOCD 缓存。
    :ivar read_validate_header_and_entry: 读取时是否把本地文件头与中央目录
        条目做交叉校验。
    :ivar read_size_max: 预留：读取时允许的最大解压后字节数。
    :ivar read_size_max_overflow: 预留：允许超出元数据声明大小的绝对字节数。
    :ivar read_size_max_overflow_percent: 预留：允许超出元数据声明大小的比例。
    :ivar extras: 未在类中声明的扩展配置。
    """

    pwd: bytes | None = None
    """解密加密的 ZIP 条目时使用的密码。"""

    # EOCD Scan
    eocd_scan_initial_chunk_size: int = 256
    """预留：扫描 ``EOCD`` 时初始的拉取分块大小；当前高层 API 尚未接入。"""
    eocd_scan_max_retry: int = 4
    """预留：扫描 ``EOCD`` 时最大拉取新分块次数。"""
    eocd_scan_rechunk_factor: int | float = 1
    """预留：当一次拉取失败时候重设分块大小乘以的系数。"""
    eocd_scan_use_cache: bool = True
    """预留：如果实例上已有拉取到的 ``EOCD`` 是否直接使用缓存而跳过扫描。"""

    # Read Action
    read_validate_header_and_entry: bool = False
    """读取时对本地文件头和中央目录入口对象进行交叉验证。"""
    read_size_max: int | None = None
    """预留：读取时最大允许的字节数（解压后），防止 Zip Bomb。"""
    read_size_max_overflow: int | None = None
    """预留：读取时最大允许的超出元数据声明的字节数。"""
    read_size_max_overflow_percent: int | float | None = None
    """预留：读取时最大允许超出元数据声明的字节数占比。"""

    # Extras
    extras: dict = dataclasses.field(default_factory=dict)
    """额外的配置项。"""

    _initialized: bool = dataclasses.field(default=False, init=False, repr=False)
    _modifiers: set = dataclasses.field(default_factory=set, init=False, repr=False)

    def __post_init__(self):
        """标记对象已完成初始化，使后续属性赋值能够被追踪。"""
        self._initialized = True

    def __setattr__(self, name, value):
        """设置字段，并记录显式修改；未知属性写入 :attr:`extras`。

        对已声明字段赋值时会把字段名加入 ``_modifiers``，这是 ``|`` 合并
        判断右侧是否覆盖左侧的依据。对未声明属性赋值时，由于 ``slots``
        会抛出 :class:`AttributeError`，这里改为写入 ``extras``。

        :param name: 属性名。
        :param value: 属性值。
        """
        if name == '_initialized':
            super(Context, self).__setattr__(name, value)
            return
        try:
            super(Context, self).__setattr__(name, value)
            if self._initialized:
                self._modifiers.add(name)
        except AttributeError:
            self.extras[name] = value

    def __getattr__(self, name):
        """在普通属性查找失败后，尝试从 :attr:`extras` 取值。

        :param name: 属性名。
        :return: ``extras`` 中对应的值。
        :raises AttributeError: ``extras`` 中也不存在该属性。
        """
        if name in self.extras:
            return self.extras[name]
        else:
            raise AttributeError(name)

    def __or__(self, other):
        """使用 ``ctx | other`` 合并两个上下文。

        :param other: 右侧的 :class:`Context`。
        :return: 新的 :class:`Context`；若 ``other`` 不是上下文则返回
            :data:`NotImplemented`。
        """
        if isinstance(other, Context):
            return _merge(self, other)

        else:
            return NotImplemented


_old_init = Context.__init__


def _init(self, *args, **kwargs):
    """包装 ``dataclass`` 生成的 ``__init__``，记录构造时显式传入的字段。

    这样即使字段值恰好等于默认值，只要调用方显式传入了它，在后续 ``|``
    合并时仍会被视为一次有意的覆盖。

    :param self: 正在构造的 :class:`Context` 实例。
    :param args: 按字段顺序传入的位置参数。
    :param kwargs: 关键字参数。
    """
    self._initialized = False
    _old_init(self, *args, **kwargs)

    for field in dataclasses.fields(Context)[:len(args)]:
        self._modifiers.add(field.name)

    for k in kwargs.keys():
        self._modifiers.add(k)


Context.__init__ = _init

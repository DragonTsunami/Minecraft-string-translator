"""
classfile/models.py - JVM Class File 数据模型

定义 .class 文件的完整结构，包括常量池、字段、方法、属性等。
所有类使用 @dataclass，便于序列化/反序列化。
"""

from dataclasses import dataclass, field
from typing import Any


# ==================== 常量池条目 ====================

@dataclass
class CpEntry:
    """常量池条目基类"""
    tag: int = 0


@dataclass
class Utf8Entry(CpEntry):
    """CONSTANT_Utf8 (tag=1): 存储原始 UTF-8 字节（不含长度前缀）"""
    tag: int = 1
    data: bytes = b''


@dataclass
class IntegerEntry(CpEntry):
    """CONSTANT_Integer (tag=3)"""
    tag: int = 3
    value: int = 0


@dataclass
class FloatEntry(CpEntry):
    """CONSTANT_Float (tag=4)"""
    tag: int = 4
    value: float = 0.0


@dataclass
class LongEntry(CpEntry):
    """CONSTANT_Long (tag=5): 占两个常量池槽位"""
    tag: int = 5
    value: int = 0


@dataclass
class DoubleEntry(CpEntry):
    """CONSTANT_Double (tag=6): 占两个常量池槽位"""
    tag: int = 6
    value: float = 0.0


@dataclass
class ClassEntry(CpEntry):
    """CONSTANT_Class (tag=7)"""
    tag: int = 7
    name_index: int = 0


@dataclass
class StringEntry(CpEntry):
    """CONSTANT_String (tag=8): 指向 CONSTANT_Utf8"""
    tag: int = 8
    string_index: int = 0


@dataclass
class FieldrefEntry(CpEntry):
    """CONSTANT_Fieldref (tag=9)"""
    tag: int = 9
    class_index: int = 0
    name_and_type_index: int = 0


@dataclass
class MethodrefEntry(CpEntry):
    """CONSTANT_Methodref (tag=10)"""
    tag: int = 10
    class_index: int = 0
    name_and_type_index: int = 0


@dataclass
class InterfaceMethodrefEntry(CpEntry):
    """CONSTANT_InterfaceMethodref (tag=11)"""
    tag: int = 11
    class_index: int = 0
    name_and_type_index: int = 0


@dataclass
class NameAndTypeEntry(CpEntry):
    """CONSTANT_NameAndType (tag=12)"""
    tag: int = 12
    name_index: int = 0
    descriptor_index: int = 0


@dataclass
class MethodHandleEntry(CpEntry):
    """CONSTANT_MethodHandle (tag=15)"""
    tag: int = 15
    reference_kind: int = 0
    reference_index: int = 0


@dataclass
class MethodTypeEntry(CpEntry):
    """CONSTANT_MethodType (tag=16)"""
    tag: int = 16
    descriptor_index: int = 0


@dataclass
class DynamicEntry(CpEntry):
    """CONSTANT_Dynamic (tag=17)"""
    tag: int = 17
    bootstrap_method_attr_index: int = 0
    name_and_type_index: int = 0


@dataclass
class InvokeDynamicEntry(CpEntry):
    """CONSTANT_InvokeDynamic (tag=18)"""
    tag: int = 18
    bootstrap_method_attr_index: int = 0
    name_and_type_index: int = 0


@dataclass
class ModuleEntry(CpEntry):
    """CONSTANT_Module (tag=19)"""
    tag: int = 19
    name_index: int = 0


@dataclass
class PackageEntry(CpEntry):
    """CONSTANT_Package (tag=20)"""
    tag: int = 20
    name_index: int = 0


@dataclass
class LongDoubleSlot(CpEntry):
    """占位符：Long/Double 占用的第二个槽位"""
    tag: int = 0


# ==================== 属性 ====================

@dataclass
class AttributeInfo:
    """通用属性（对于不识别的属性，存储原始字节）"""
    name_index: int = 0
    data: bytes = b''


@dataclass
class ExceptionTableEntry:
    """Code 属性中的异常处理表条目"""
    start_pc: int = 0
    end_pc: int = 0
    handler_pc: int = 0
    catch_type: int = 0


@dataclass
class CodeAttribute(AttributeInfo):
    """Code 属性：方法的字节码"""
    max_stack: int = 0
    max_locals: int = 0
    code: bytes = b''
    exception_table: list[ExceptionTableEntry] = field(default_factory=list)
    nested_attributes: list[AttributeInfo] = field(default_factory=list)


# ==================== 类成员 ====================

@dataclass
class FieldInfo:
    """字段信息"""
    access_flags: int = 0
    name_index: int = 0
    descriptor_index: int = 0
    attributes: list[AttributeInfo] = field(default_factory=list)


@dataclass
class MethodInfo:
    """方法信息"""
    access_flags: int = 0
    name_index: int = 0
    descriptor_index: int = 0
    attributes: list[AttributeInfo] = field(default_factory=list)


# ==================== 常量池 ====================

@dataclass
class ConstantPool:
    """
    常量池，entries[0] 对应 JVM 索引 1。
    Long/Double 的第二个槽位用 LongDoubleSlot 占位。
    """
    entries: list[CpEntry] = field(default_factory=list)

    def get(self, index: int) -> CpEntry:
        """获取 JVM 索引对应的条目（index 从 1 开始）"""
        return self.entries[index - 1]

    @property
    def pool_count(self) -> int:
        """JVM 常量池计数 (1-based, entries 数量 + 1)"""
        return len(self.entries) + 1


# ==================== ClassFile ====================

@dataclass
class ClassFile:
    """完整的 .class 文件结构"""
    magic: int = 0xCAFEBABE
    minor_version: int = 0
    major_version: int = 65          # Java 21
    constant_pool: ConstantPool = field(default_factory=ConstantPool)
    access_flags: int = 0
    this_class: int = 0
    super_class: int = 0
    interfaces: list[int] = field(default_factory=list)
    fields: list[FieldInfo] = field(default_factory=list)
    methods: list[MethodInfo] = field(default_factory=list)
    attributes: list[AttributeInfo] = field(default_factory=list)

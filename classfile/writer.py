"""
classfile/writer.py - JVM .class 文件序列化器

将 ClassFile 数据结构序列化为符合 JVM 规范的 .class 二进制字节流。
"""

import struct
import io

from .models import (
    ClassFile, ConstantPool, CpEntry,
    Utf8Entry, IntegerEntry, FloatEntry, LongEntry, DoubleEntry,
    ClassEntry, StringEntry, FieldrefEntry, MethodrefEntry,
    InterfaceMethodrefEntry, NameAndTypeEntry, MethodHandleEntry,
    MethodTypeEntry, DynamicEntry, InvokeDynamicEntry,
    ModuleEntry, PackageEntry, LongDoubleSlot,
    AttributeInfo, CodeAttribute,
    FieldInfo, MethodInfo,
)


class BinaryWriter:
    """Big-Endian 二进制写入器"""

    def __init__(self):
        self._buf = io.BytesIO()

    def write_u1(self, value: int):
        self._buf.write(struct.pack('>B', value))

    def write_u2(self, value: int):
        self._buf.write(struct.pack('>H', value))

    def write_u4(self, value: int):
        self._buf.write(struct.pack('>I', value))

    def write_bytes(self, data: bytes):
        self._buf.write(data)

    def write_utf8(self, data: bytes):
        """写入 CONSTANT_Utf8: u2 长度 + 字节数据"""
        self.write_u2(len(data))
        self.write_bytes(data)

    def data(self) -> bytes:
        return self._buf.getvalue()


class ClassFileWriter:
    """
    将 ClassFile 对象序列化为 .class 字节流。

    由于不增删常量池条目，所有索引保持不变，
    仅 Utf8Entry.data 可能被修改过（长度变化），
    writer 自动适配。
    """

    def write(self, cf: ClassFile) -> bytes:
        w = BinaryWriter()

        # 1. Magic + 版本号
        w.write_u4(cf.magic)
        w.write_u2(cf.minor_version)
        w.write_u2(cf.major_version)

        # 2. 常量池
        self._write_constant_pool(w, cf.constant_pool)

        # 3. 类头
        w.write_u2(cf.access_flags)
        w.write_u2(cf.this_class)
        w.write_u2(cf.super_class)

        # 4. 接口
        self._write_interfaces(w, cf.interfaces)

        # 5. 字段
        self._write_fields(w, cf.fields)

        # 6. 方法
        self._write_methods(w, cf.methods)

        # 7. 类属性
        self._write_attributes(w, cf.attributes)

        return w.data()

    def _write_constant_pool(self, w: BinaryWriter, cp: ConstantPool):
        # pool_count = 条目数 + 1 (1-based)
        w.write_u2(cp.pool_count)

        for entry in cp.entries:
            if isinstance(entry, LongDoubleSlot):
                # 占位槽不写任何内容（它属于前一个 Long/Double 的空间）
                continue

            w.write_u1(entry.tag)
            self._write_cp_entry(w, entry)

    def _write_cp_entry(self, w: BinaryWriter, entry: CpEntry):
        if isinstance(entry, Utf8Entry):
            w.write_utf8(entry.data)
        elif isinstance(entry, IntegerEntry):
            w.write_u4(entry.value & 0xFFFFFFFF)
        elif isinstance(entry, FloatEntry):
            w.write_u4(struct.unpack('>I', struct.pack('>f', entry.value))[0])
        elif isinstance(entry, LongEntry):
            w.write_u4((entry.value >> 32) & 0xFFFFFFFF)
            w.write_u4(entry.value & 0xFFFFFFFF)
        elif isinstance(entry, DoubleEntry):
            bits = struct.unpack('>Q', struct.pack('>d', entry.value))[0]
            w.write_u4((bits >> 32) & 0xFFFFFFFF)
            w.write_u4(bits & 0xFFFFFFFF)
        elif isinstance(entry, ClassEntry):
            w.write_u2(entry.name_index)
        elif isinstance(entry, StringEntry):
            w.write_u2(entry.string_index)
        elif isinstance(entry, (FieldrefEntry, MethodrefEntry, InterfaceMethodrefEntry)):
            w.write_u2(entry.class_index)
            w.write_u2(entry.name_and_type_index)
        elif isinstance(entry, NameAndTypeEntry):
            w.write_u2(entry.name_index)
            w.write_u2(entry.descriptor_index)
        elif isinstance(entry, MethodHandleEntry):
            w.write_u1(entry.reference_kind)
            w.write_u2(entry.reference_index)
        elif isinstance(entry, MethodTypeEntry):
            w.write_u2(entry.descriptor_index)
        elif isinstance(entry, (DynamicEntry, InvokeDynamicEntry)):
            w.write_u2(entry.bootstrap_method_attr_index)
            w.write_u2(entry.name_and_type_index)
        elif isinstance(entry, (ModuleEntry, PackageEntry)):
            w.write_u2(entry.name_index)

    def _write_interfaces(self, w: BinaryWriter, interfaces: list[int]):
        w.write_u2(len(interfaces))
        for iface in interfaces:
            w.write_u2(iface)

    def _write_fields(self, w: BinaryWriter, fields: list[FieldInfo]):
        w.write_u2(len(fields))
        for f in fields:
            w.write_u2(f.access_flags)
            w.write_u2(f.name_index)
            w.write_u2(f.descriptor_index)
            self._write_attributes(w, f.attributes)

    def _write_methods(self, w: BinaryWriter, methods: list[MethodInfo]):
        w.write_u2(len(methods))
        for m in methods:
            w.write_u2(m.access_flags)
            w.write_u2(m.name_index)
            w.write_u2(m.descriptor_index)
            self._write_attributes(w, m.attributes)

    def _write_attributes(self, w: BinaryWriter, attrs: list[AttributeInfo]):
        w.write_u2(len(attrs))
        for attr in attrs:
            w.write_u2(attr.name_index)

            if isinstance(attr, CodeAttribute):
                # 序列化 Code 属性
                self._write_code_attribute(w, attr)
            else:
                # 通用属性：原样写入
                w.write_u4(len(attr.data))
                w.write_bytes(attr.data)

    def _write_code_attribute(self, w: BinaryWriter, attr: CodeAttribute):
        # Code 属性需要计算总长度：max_stack(2) + max_locals(2) + code_length(4)
        #   + code + exception_table + nested_attributes
        code_attr_data = BinaryWriter()
        code_attr_data.write_u2(attr.max_stack)
        code_attr_data.write_u2(attr.max_locals)
        code_attr_data.write_u4(len(attr.code))
        code_attr_data.write_bytes(attr.code)
        code_attr_data.write_u2(len(attr.exception_table))
        for exc in attr.exception_table:
            code_attr_data.write_u2(exc.start_pc)
            code_attr_data.write_u2(exc.end_pc)
            code_attr_data.write_u2(exc.handler_pc)
            code_attr_data.write_u2(exc.catch_type)
        # 嵌套属性
        nested_data = BinaryWriter()
        self._write_attributes_raw(nested_data, attr.nested_attributes)
        code_attr_data.write_bytes(nested_data.data())

        raw = code_attr_data.data()
        w.write_u4(len(raw))
        w.write_bytes(raw)

    def _write_attributes_raw(self, w: BinaryWriter, attrs: list[AttributeInfo]):
        """写入属性（内部使用，给 CodeAttribute 的嵌套属性用）"""
        w.write_u2(len(attrs))
        for attr in attrs:
            w.write_u2(attr.name_index)
            if isinstance(attr, CodeAttribute):
                self._write_code_attribute(w, attr)
            else:
                w.write_u4(len(attr.data))
                w.write_bytes(attr.data)

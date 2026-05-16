"""
classfile/parser.py - JVM .class 文件二进制解析器

将 .class 文件的原始字节流解析为 models.py 中的数据结构。
支持 Java 1.0 到 Java 23 的所有 class 文件格式。
"""

import io
import struct
from typing import Any

from .models import (
    ClassFile, ConstantPool, CpEntry,
    Utf8Entry, IntegerEntry, FloatEntry, LongEntry, DoubleEntry,
    ClassEntry, StringEntry, FieldrefEntry, MethodrefEntry,
    InterfaceMethodrefEntry, NameAndTypeEntry, MethodHandleEntry,
    MethodTypeEntry, DynamicEntry, InvokeDynamicEntry,
    ModuleEntry, PackageEntry, LongDoubleSlot,
    AttributeInfo, CodeAttribute, ExceptionTableEntry,
    FieldInfo, MethodInfo,
)


class ClassFileError(Exception):
    pass


class BinaryReader:
    """
    Big-Endian 二进制读取器，封装 struct.unpack 调用。
    所有 JVM class 文件使用 big-endian 字节序。
    """

    def __init__(self, data: bytes):
        self._buf = io.BytesIO(data)
        self._data = data

    def read_u1(self) -> int:
        result = self._buf.read(1)
        if not result:
            raise ClassFileError("Unexpected EOF")
        return result[0]

    def read_u2(self) -> int:
        data = self._buf.read(2)
        if len(data) < 2:
            raise ClassFileError(f"Unexpected EOF reading u2, got {len(data)} bytes")
        return struct.unpack('>H', data)[0]

    def read_u4(self) -> int:
        data = self._buf.read(4)
        if len(data) < 4:
            raise ClassFileError(f"Unexpected EOF reading u4, got {len(data)} bytes")
        return struct.unpack('>I', data)[0]

    def read_bytes(self, n: int) -> bytes:
        return self._buf.read(n)

    def read_utf8(self) -> bytes:
        """读取 u2 长度前缀 + 原始字节（不包含长度前缀）"""
        length = self.read_u2()
        return self._buf.read(length)

    def pos(self) -> int:
        return self._buf.tell()

    def skip(self, n: int) -> None:
        self._buf.seek(n, io.SEEK_CUR)

    def remaining(self) -> int:
        return len(self._data) - self._buf.tell()


class ClassFileParser:
    """
    将 .class 文件字节流解析为 ClassFile 结构。

    过程:
    1. 验证 magic number (0xCAFEBABE)
    2. 读取版本号
    3. 解析常量池
    4. 解析类头 (access_flags, this_class, super_class)
    5. 解析接口列表
    6. 解析字段列表
    7. 解析方法列表
    8. 解析类属性
    """

    def parse(self, data: bytes) -> ClassFile:
        r = BinaryReader(data)

        magic = r.read_u4()
        if magic != 0xCAFEBABE:
            raise ClassFileError(
                f"Invalid magic number: 0x{magic:08X}, expected 0xCAFEBABE"
            )

        minor = r.read_u2()
        major = r.read_u2()

        cp = self._parse_constant_pool(r)

        access = r.read_u2()
        this = r.read_u2()
        super_ = r.read_u2()

        interfaces = self._parse_interfaces(r)
        fields = self._parse_fields(r, cp)
        methods = self._parse_methods(r, cp)
        attrs = self._parse_attributes(r, cp)

        return ClassFile(
            magic=magic,
            minor_version=minor,
            major_version=major,
            constant_pool=cp,
            access_flags=access,
            this_class=this,
            super_class=super_,
            interfaces=interfaces,
            fields=fields,
            methods=methods,
            attributes=attrs,
        )

    # ==================== 常量池 ====================

    def _parse_constant_pool(self, r: BinaryReader) -> ConstantPool:
        pool_count = r.read_u2()
        entries: list[CpEntry] = []
        i = 1

        while i < pool_count:
            tag = r.read_u1()
            entry = self._parse_cp_entry(r, tag)
            entries.append(entry)
            i += 1

            # Long 和 Double 占两个槽位
            if tag in (5, 6):
                entries.append(LongDoubleSlot())
                i += 1

        return ConstantPool(entries=entries)

    def _parse_cp_entry(self, r: BinaryReader, tag: int) -> CpEntry:
        if tag == 1:
            # CONSTANT_Utf8: u2 length + bytes
            return Utf8Entry(data=r.read_utf8())
        elif tag == 3:
            return IntegerEntry(value=struct.unpack('>i', struct.pack('>I', r.read_u4()))[0])
        elif tag == 4:
            return FloatEntry(value=struct.unpack('>f', struct.pack('>I', r.read_u4()))[0])
        elif tag == 5:
            high = r.read_u4()
            low = r.read_u4()
            return LongEntry(value=(high << 32) | low)
        elif tag == 6:
            high = r.read_u4()
            low = r.read_u4()
            bits = (high << 32) | low
            return DoubleEntry(value=struct.unpack('>d', struct.pack('>Q', bits))[0])
        elif tag == 7:
            return ClassEntry(name_index=r.read_u2())
        elif tag == 8:
            return StringEntry(string_index=r.read_u2())
        elif tag == 9:
            return FieldrefEntry(class_index=r.read_u2(), name_and_type_index=r.read_u2())
        elif tag == 10:
            return MethodrefEntry(class_index=r.read_u2(), name_and_type_index=r.read_u2())
        elif tag == 11:
            return InterfaceMethodrefEntry(class_index=r.read_u2(), name_and_type_index=r.read_u2())
        elif tag == 12:
            return NameAndTypeEntry(name_index=r.read_u2(), descriptor_index=r.read_u2())
        elif tag == 15:
            return MethodHandleEntry(reference_kind=r.read_u1(), reference_index=r.read_u2())
        elif tag == 16:
            return MethodTypeEntry(descriptor_index=r.read_u2())
        elif tag == 17:
            return DynamicEntry(
                bootstrap_method_attr_index=r.read_u2(),
                name_and_type_index=r.read_u2(),
            )
        elif tag == 18:
            return InvokeDynamicEntry(
                bootstrap_method_attr_index=r.read_u2(),
                name_and_type_index=r.read_u2(),
            )
        elif tag == 19:
            return ModuleEntry(name_index=r.read_u2())
        elif tag == 20:
            return PackageEntry(name_index=r.read_u2())
        else:
            raise ClassFileError(f"Unknown constant pool tag: {tag} at offset {r.pos() - 1}")

    # ==================== 接口 ====================

    def _parse_interfaces(self, r: BinaryReader) -> list[int]:
        count = r.read_u2()
        return [r.read_u2() for _ in range(count)]

    # ==================== 字段 ====================

    def _parse_fields(self, r: BinaryReader, cp: ConstantPool) -> list[FieldInfo]:
        count = r.read_u2()
        fields = []
        for _ in range(count):
            fields.append(FieldInfo(
                access_flags=r.read_u2(),
                name_index=r.read_u2(),
                descriptor_index=r.read_u2(),
                attributes=self._parse_attributes(r, cp),
            ))
        return fields

    # ==================== 方法 ====================

    def _parse_methods(self, r: BinaryReader, cp: ConstantPool) -> list[MethodInfo]:
        count = r.read_u2()
        methods = []
        for _ in range(count):
            methods.append(MethodInfo(
                access_flags=r.read_u2(),
                name_index=r.read_u2(),
                descriptor_index=r.read_u2(),
                attributes=self._parse_attributes(r, cp),
            ))
        return methods

    # ==================== 属性 ====================

    def _parse_attributes(self, r: BinaryReader, cp: ConstantPool) -> list[AttributeInfo]:
        count = r.read_u2()
        attrs = []
        for _ in range(count):
            name_index = r.read_u2()
            attr_len = r.read_u4()

            # 获取属性名，判断是否为 Code 属性
            attr_name = self._utf8_at(cp, name_index)

            if attr_name == b"Code":
                attrs.append(self._parse_code_attribute(r, cp, name_index))
            else:
                # 未知属性：原样保存
                attrs.append(AttributeInfo(
                    name_index=name_index,
                    data=r.read_bytes(attr_len),
                ))
        return attrs

    def _parse_code_attribute(self, r: BinaryReader, cp: ConstantPool, name_index: int) -> CodeAttribute:
        max_stack = r.read_u2()
        max_locals = r.read_u2()

        code_length = r.read_u4()
        code = r.read_bytes(code_length)

        # 异常表
        exception_count = r.read_u2()
        exceptions = []
        for _ in range(exception_count):
            exceptions.append(ExceptionTableEntry(
                start_pc=r.read_u2(),
                end_pc=r.read_u2(),
                handler_pc=r.read_u2(),
                catch_type=r.read_u2(),
            ))

        # Code 属性的嵌套属性
        nested = self._parse_attributes(r, cp)

        return CodeAttribute(
            name_index=name_index,
            max_stack=max_stack,
            max_locals=max_locals,
            code=code,
            exception_table=exceptions,
            nested_attributes=nested,
        )

    def _utf8_at(self, cp: ConstantPool, index: int) -> bytes:
        """获取常量池中指定索引处的 Utf8 字符串"""
        if index == 0 or index > len(cp.entries):
            return b""
        entry = cp.entries[index - 1]
        if isinstance(entry, Utf8Entry):
            return entry.data
        return b""

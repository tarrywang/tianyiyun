"""
文件扫描模块
递归扫描文件夹，生成待上传文件列表
"""

import logging
from pathlib import Path
from typing import Generator, Dict


logger = logging.getLogger(__name__)


class FileScanner:
    """文件扫描器"""

    def __init__(self, base_path: Path, preserve_structure: bool = True):
        """
        初始化文件扫描器

        Args:
            base_path: 基础路径（要上传的文件或文件夹）
            preserve_structure: 是否保留目录结构
        """
        self.base_path = Path(base_path).resolve()
        self.preserve_structure = preserve_structure

        if not self.base_path.exists():
            raise FileNotFoundError(f"路径不存在: {self.base_path}")

        logger.info(f"初始化文件扫描器: {self.base_path}")

    def scan(self, object_prefix: str = "") -> Generator[Dict, None, None]:
        """
        扫描文件

        Args:
            object_prefix: 对象存储中的键名前缀

        Yields:
            文件信息字典，包含:
                - local_path: 本地文件路径 (Path)
                - object_key: 对象存储键名 (str)
                - size: 文件大小 (int)
                - relative_path: 相对路径 (str)
        """
        if self.base_path.is_file():
            # 如果是单个文件
            yield self._create_file_info(self.base_path, object_prefix)
        else:
            # 如果是文件夹
            yield from self._scan_directory(self.base_path, object_prefix)

    def _scan_directory(self, directory: Path, object_prefix: str) -> Generator[Dict, None, None]:
        """
        递归扫描目录

        Args:
            directory: 目录路径
            object_prefix: 对象键名前缀

        Yields:
            文件信息字典
        """
        file_count = 0

        for item in directory.rglob('*'):
            if item.is_file():
                try:
                    yield self._create_file_info(item, object_prefix)
                    file_count += 1
                except Exception as e:
                    logger.error(f"扫描文件失败: {item}, 错误: {e}")

        logger.info(f"扫描完成，共发现 {file_count} 个文件")

    def _create_file_info(self, file_path: Path, object_prefix: str) -> Dict:
        """
        创建文件信息字典

        Args:
            file_path: 文件路径
            object_prefix: 对象键名前缀

        Returns:
            文件信息字典
        """
        # 计算相对路径
        if self.preserve_structure:
            if self.base_path.is_file():
                # 单文件上传，使用文件名
                relative_path = file_path.name
            else:
                # 文件夹上传，保留目录结构
                relative_path = str(file_path.relative_to(self.base_path))
        else:
            # 不保留目录结构，只使用文件名
            relative_path = file_path.name

        # 构建对象键名
        object_key = self._build_object_key(object_prefix, relative_path)

        # 获取文件大小
        file_size = file_path.stat().st_size

        logger.debug(f"扫描文件: {file_path} -> {object_key} ({self._format_size(file_size)})")

        return {
            'local_path': file_path,
            'object_key': object_key,
            'size': file_size,
            'relative_path': relative_path
        }

    @staticmethod
    def _build_object_key(prefix: str, relative_path: str) -> str:
        """
        构建对象键名

        Args:
            prefix: 前缀
            relative_path: 相对路径

        Returns:
            对象键名
        """
        # 统一使用正斜杠作为路径分隔符（对象存储标准）
        relative_path = relative_path.replace('\\', '/')

        if prefix:
            # 确保前缀不以斜杠开头，以斜杠结尾
            prefix = prefix.strip('/')
            return f"{prefix}/{relative_path}"
        else:
            return relative_path

    @staticmethod
    def _format_size(size: int) -> str:
        """
        格式化文件大小

        Args:
            size: 字节数

        Returns:
            格式化的大小字符串
        """
        for unit in ['B', 'KB', 'MB', 'GB', 'TB']:
            if size < 1024.0:
                return f"{size:.2f} {unit}"
            size /= 1024.0
        return f"{size:.2f} PB"

    def count_files(self) -> int:
        """
        统计文件数量

        Returns:
            文件总数
        """
        if self.base_path.is_file():
            return 1

        return sum(1 for item in self.base_path.rglob('*') if item.is_file())

    def calculate_total_size(self) -> int:
        """
        计算文件总大小

        Returns:
            总大小（字节）
        """
        if self.base_path.is_file():
            return self.base_path.stat().st_size

        total_size = 0
        for item in self.base_path.rglob('*'):
            if item.is_file():
                try:
                    total_size += item.stat().st_size
                except Exception as e:
                    logger.error(f"获取文件大小失败: {item}, 错误: {e}")

        return total_size
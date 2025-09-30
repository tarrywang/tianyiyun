"""
进度跟踪模块
使用tqdm显示上传进度
"""

import logging
from tqdm import tqdm


logger = logging.getLogger(__name__)


class ProgressTracker:
    """进度跟踪器"""

    def __init__(self, total: int, desc: str = "上传进度", unit: str = "B"):
        """
        初始化进度跟踪器

        Args:
            total: 总大小（字节）
            desc: 描述文本
            unit: 单位
        """
        self.total = total
        self.desc = desc
        self.unit = unit

        self.pbar = tqdm(
            total=total,
            desc=desc,
            unit=unit,
            unit_scale=True,
            unit_divisor=1024,
            ncols=100
        )

        logger.debug(f"进度跟踪器初始化: {desc}, 总大小={self._format_size(total)}")

    def update(self, n: int):
        """
        更新进度

        Args:
            n: 增加的字节数
        """
        self.pbar.update(n)

    def set_description(self, desc: str):
        """
        设置描述文本

        Args:
            desc: 描述文本
        """
        self.pbar.set_description(desc)

    def close(self):
        """关闭进度条"""
        self.pbar.close()

    def __enter__(self):
        """上下文管理器入口"""
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        """上下文管理器出口"""
        self.close()

    @staticmethod
    def _format_size(size: int) -> str:
        """格式化文件大小"""
        for unit in ['B', 'KB', 'MB', 'GB', 'TB']:
            if size < 1024.0:
                return f"{size:.2f} {unit}"
            size /= 1024.0
        return f"{size:.2f} PB"
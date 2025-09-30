"""
配置管理模块
"""

import os
import yaml
from pathlib import Path
from typing import Dict, Any


class Config:
    """配置管理类"""

    def __init__(self, config_path: str = None):
        """
        初始化配置

        Args:
            config_path: 配置文件路径，默认为 config/config.yaml
        """
        if config_path is None:
            config_path = Path(__file__).parent.parent / "config" / "config.yaml"

        self.config_path = Path(config_path)
        self._config: Dict[str, Any] = {}
        self.load()

    def load(self):
        """加载配置文件"""
        if not self.config_path.exists():
            raise FileNotFoundError(f"配置文件不存在: {self.config_path}")

        with open(self.config_path, "r", encoding="utf-8") as f:
            self._config = yaml.safe_load(f)

        # 验证必需配置项
        self._validate()

    def _validate(self):
        """验证配置项"""
        required_keys = [
            ("tianyi_cloud", "access_key"),
            ("tianyi_cloud", "secret_key"),
            ("tianyi_cloud", "endpoint"),
            ("tianyi_cloud", "bucket"),
        ]

        for keys in required_keys:
            value = self._config
            for key in keys:
                value = value.get(key)
                if value is None:
                    raise ValueError(f"缺少必需配置项: {'.'.join(keys)}")

    def get(self, *keys, default=None):
        """
        获取配置项

        Args:
            *keys: 配置路径，例如 get('tianyi_cloud', 'access_key')
            default: 默认值

        Returns:
            配置值
        """
        value = self._config
        for key in keys:
            if isinstance(value, dict):
                value = value.get(key)
                if value is None:
                    return default
            else:
                return default
        return value

    @property
    def access_key(self) -> str:
        """获取访问密钥"""
        return self.get("tianyi_cloud", "access_key")

    @property
    def secret_key(self) -> str:
        """获取密钥"""
        return self.get("tianyi_cloud", "secret_key")

    @property
    def endpoint(self) -> str:
        """获取端点"""
        return self.get("tianyi_cloud", "endpoint")

    @property
    def bucket(self) -> str:
        """获取存储桶名称"""
        return self.get("tianyi_cloud", "bucket")

    @property
    def region(self) -> str:
        """获取区域"""
        return self.get("tianyi_cloud", "region", default="cn")

    @property
    def chunk_size(self) -> int:
        """获取分片大小"""
        return self.get("upload_settings", "chunk_size", default=10485760)

    @property
    def multipart_threshold(self) -> int:
        """获取大文件阈值"""
        return self.get("upload_settings", "multipart_threshold", default=5242880)

    @property
    def max_workers(self) -> int:
        """获取最大并发数"""
        return self.get("upload_settings", "max_workers", default=5)

    @property
    def retry_times(self) -> int:
        """获取重试次数"""
        return self.get("upload_settings", "retry_times", default=3)

    @property
    def timeout(self) -> int:
        """获取超时时间"""
        return self.get("upload_settings", "timeout", default=300)

    @property
    def resume_enabled(self) -> bool:
        """是否启用断点续传"""
        return self.get("resume_settings", "enabled", default=True)

    @property
    def database_path(self) -> str:
        """获取断点续传数据库路径"""
        return self.get("resume_settings", "database_path", default=".upload_resume.db")

    @property
    def log_level(self) -> str:
        """获取日志级别"""
        return self.get("logging", "level", default="INFO")

    @property
    def log_file(self) -> str:
        """获取日志文件路径"""
        return self.get("logging", "file", default="")
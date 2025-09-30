"""
天翼云对象存储客户端封装
使用boto3兼容S3协议访问天翼云OOS
"""

import hashlib
import logging
import os
from pathlib import Path
from typing import Dict, List, Optional
import boto3
from botocore.config import Config as BotoConfig
from botocore.exceptions import ClientError, NoCredentialsError


logger = logging.getLogger(__name__)


class OOSClient:
    """天翼云对象存储客户端"""

    def __init__(self, access_key: str, secret_key: str, endpoint: str,
                 region: str = "cn", timeout: int = 300):
        """
        初始化OOS客户端

        Args:
            access_key: 访问密钥
            secret_key: 密钥
            endpoint: 对象存储端点
            region: 区域
            timeout: 超时时间（秒）
        """
        self.access_key = access_key
        self.secret_key = secret_key
        self.endpoint = endpoint
        self.region = region

        # 设置环境变量禁用SHA256校验（天翼云OOS兼容性）
        os.environ['AWS_METADATA_SERVICE_TIMEOUT'] = '5'
        os.environ['AWS_METADATA_SERVICE_NUM_ATTEMPTS'] = '2'

        # 配置boto3客户端（天翼云OOS需要特定配置）
        boto_config = BotoConfig(
            region_name=region,
            connect_timeout=timeout,
            read_timeout=timeout,
            retries={'max_attempts': 3},
            signature_version='s3',  # 使用签名版本2（兼容性更好）
            s3={
                'addressing_style': 'path',  # 路径寻址模式（兼容天翼云）
            }
        )

        # 创建S3客户端
        self.s3_client = boto3.client(
            's3',
            aws_access_key_id=access_key,
            aws_secret_access_key=secret_key,
            endpoint_url=endpoint,
            config=boto_config,
            verify=True  # 验证SSL证书
        )

        # 注册事件处理器：使用UNSIGNED-PAYLOAD（天翼云OOS兼容）
        self.s3_client.meta.events.register_first(
            'before-call',
            self._set_unsigned_payload
        )

        logger.info(f"OOS客户端初始化成功: {endpoint}")

    @staticmethod
    def _set_unsigned_payload(event_name=None, **kwargs):
        """设置UNSIGNED-PAYLOAD的事件处理器"""
        # 在请求上下文中设置unsigned_payload标记
        if 'context' in kwargs:
            kwargs['context']['unsigned_payload'] = True

    def upload_file(self, file_path: Path, object_key: str, bucket: str) -> bool:
        """
        上传单个文件（小文件）

        Args:
            file_path: 本地文件路径
            object_key: 对象存储中的键名
            bucket: 存储桶名称

        Returns:
            是否上传成功
        """
        try:
            # 使用put_object上传文件
            with open(file_path, 'rb') as f:
                self.s3_client.put_object(
                    Bucket=bucket,
                    Key=object_key,
                    Body=f
                )
            logger.info(f"文件上传成功: {object_key}")
            return True
        except ClientError as e:
            logger.error(f"文件上传失败: {object_key}, 错误: {e}")
            return False

    def initiate_multipart_upload(self, object_key: str, bucket: str) -> Optional[str]:
        """
        初始化分片上传

        Args:
            object_key: 对象键名
            bucket: 存储桶名称

        Returns:
            上传ID，失败返回None
        """
        try:
            response = self.s3_client.create_multipart_upload(
                Bucket=bucket,
                Key=object_key
            )
            upload_id = response['UploadId']
            logger.info(f"初始化分片上传成功: {object_key}, UploadId: {upload_id}")
            return upload_id
        except ClientError as e:
            logger.error(f"初始化分片上传失败: {object_key}, 错误: {e}")
            return None

    def upload_part(self, file_path: Path, object_key: str, bucket: str,
                    upload_id: str, part_number: int, offset: int,
                    size: int) -> Optional[Dict]:
        """
        上传单个分片

        Args:
            file_path: 本地文件路径
            object_key: 对象键名
            bucket: 存储桶名称
            upload_id: 上传ID
            part_number: 分片编号（从1开始）
            offset: 文件偏移量
            size: 分片大小

        Returns:
            分片信息字典 {'PartNumber': int, 'ETag': str}，失败返回None
        """
        try:
            with open(file_path, 'rb') as f:
                f.seek(offset)
                data = f.read(size)

            response = self.s3_client.upload_part(
                Bucket=bucket,
                Key=object_key,
                UploadId=upload_id,
                PartNumber=part_number,
                Body=data
            )

            etag = response['ETag']
            logger.debug(f"分片上传成功: {object_key}, Part {part_number}, ETag: {etag}")

            return {
                'PartNumber': part_number,
                'ETag': etag
            }
        except ClientError as e:
            logger.error(f"分片上传失败: {object_key}, Part {part_number}, 错误: {e}")
            return None

    def complete_multipart_upload(self, object_key: str, bucket: str,
                                   upload_id: str, parts: List[Dict]) -> bool:
        """
        完成分片上传

        Args:
            object_key: 对象键名
            bucket: 存储桶名称
            upload_id: 上传ID
            parts: 分片列表，格式 [{'PartNumber': int, 'ETag': str}, ...]

        Returns:
            是否成功
        """
        try:
            # 按分片编号排序
            parts_sorted = sorted(parts, key=lambda x: x['PartNumber'])

            self.s3_client.complete_multipart_upload(
                Bucket=bucket,
                Key=object_key,
                UploadId=upload_id,
                MultipartUpload={'Parts': parts_sorted}
            )

            logger.info(f"完成分片上传: {object_key}, 总分片数: {len(parts)}")
            return True
        except ClientError as e:
            logger.error(f"完成分片上传失败: {object_key}, 错误: {e}")
            return False

    def abort_multipart_upload(self, object_key: str, bucket: str, upload_id: str) -> bool:
        """
        中止分片上传

        Args:
            object_key: 对象键名
            bucket: 存储桶名称
            upload_id: 上传ID

        Returns:
            是否成功
        """
        try:
            self.s3_client.abort_multipart_upload(
                Bucket=bucket,
                Key=object_key,
                UploadId=upload_id
            )
            logger.info(f"中止分片上传: {object_key}, UploadId: {upload_id}")
            return True
        except ClientError as e:
            logger.error(f"中止分片上传失败: {object_key}, 错误: {e}")
            return False

    def list_multipart_uploads(self, bucket: str, prefix: str = "") -> List[Dict]:
        """
        列出未完成的分片上传

        Args:
            bucket: 存储桶名称
            prefix: 对象键名前缀

        Returns:
            未完成的上传列表
        """
        try:
            response = self.s3_client.list_multipart_uploads(
                Bucket=bucket,
                Prefix=prefix
            )
            uploads = response.get('Uploads', [])
            logger.debug(f"未完成的分片上传数量: {len(uploads)}")
            return uploads
        except ClientError as e:
            logger.error(f"列出分片上传失败: {e}")
            return []

    def list_parts(self, object_key: str, bucket: str, upload_id: str) -> List[Dict]:
        """
        列出已上传的分片

        Args:
            object_key: 对象键名
            bucket: 存储桶名称
            upload_id: 上传ID

        Returns:
            已上传的分片列表
        """
        try:
            response = self.s3_client.list_parts(
                Bucket=bucket,
                Key=object_key,
                UploadId=upload_id
            )
            parts = response.get('Parts', [])
            logger.debug(f"已上传分片数量: {len(parts)}")
            return parts
        except ClientError as e:
            logger.error(f"列出分片失败: {e}")
            return []

    @staticmethod
    def calculate_md5(file_path: Path, offset: int = 0, size: int = None) -> str:
        """
        计算文件或文件片段的MD5

        Args:
            file_path: 文件路径
            offset: 偏移量
            size: 读取大小，None表示读取到文件末尾

        Returns:
            MD5哈希值
        """
        md5_hash = hashlib.md5()
        with open(file_path, 'rb') as f:
            f.seek(offset)
            remaining = size

            while True:
                chunk_size = 8192 if size is None else min(8192, remaining)
                if chunk_size == 0:
                    break

                chunk = f.read(chunk_size)
                if not chunk:
                    break

                md5_hash.update(chunk)

                if size is not None:
                    remaining -= len(chunk)
                    if remaining <= 0:
                        break

        return md5_hash.hexdigest()
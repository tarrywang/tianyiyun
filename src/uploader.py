"""
上传管理模块
实现大文件分片上传、并发控制、断点续传等功能
"""

import logging
import math
from pathlib import Path
from typing import Dict, List, Optional
from concurrent.futures import ThreadPoolExecutor, as_completed

from .client import OOSClient
from .database import ResumeDatabase
from .progress import ProgressTracker


logger = logging.getLogger(__name__)


class Uploader:
    """文件上传管理器"""

    def __init__(self, client: OOSClient, bucket: str,
                 chunk_size: int = 10485760,
                 multipart_threshold: int = 5242880,
                 max_workers: int = 5,
                 retry_times: int = 3,
                 resume_db: Optional[ResumeDatabase] = None):
        """
        初始化上传管理器

        Args:
            client: OOS客户端
            bucket: 存储桶名称
            chunk_size: 分片大小（字节），默认10MB
            multipart_threshold: 大文件阈值（字节），默认5MB
            max_workers: 最大并发数
            retry_times: 失败重试次数
            resume_db: 断点续传数据库
        """
        self.client = client
        self.bucket = bucket
        self.chunk_size = chunk_size
        self.multipart_threshold = multipart_threshold
        self.max_workers = max_workers
        self.retry_times = retry_times
        self.resume_db = resume_db

        logger.info(f"上传管理器初始化: bucket={bucket}, chunk_size={chunk_size}, "
                   f"threshold={multipart_threshold}, workers={max_workers}")

    def upload_file(self, file_info: Dict, progress: Optional[ProgressTracker] = None) -> bool:
        """
        上传单个文件（自动选择上传策略）

        Args:
            file_info: 文件信息字典
            progress: 进度跟踪器

        Returns:
            是否上传成功
        """
        local_path = file_info['local_path']
        object_key = file_info['object_key']
        file_size = file_info['size']

        logger.info(f"开始上传: {object_key} ({self._format_size(file_size)})")

        # 检查是否需要分片上传
        if file_size >= self.multipart_threshold:
            return self._upload_multipart(local_path, object_key, file_size, progress)
        else:
            return self._upload_simple(local_path, object_key, file_size, progress)

    def _upload_simple(self, local_path: Path, object_key: str,
                      file_size: int, progress: Optional[ProgressTracker] = None) -> bool:
        """
        简单上传（小文件）

        Args:
            local_path: 本地文件路径
            object_key: 对象键名
            file_size: 文件大小
            progress: 进度跟踪器

        Returns:
            是否成功
        """
        for attempt in range(self.retry_times):
            try:
                success = self.client.upload_file(local_path, object_key, self.bucket)

                if success:
                    if progress:
                        progress.update(file_size)
                    logger.info(f"上传成功: {object_key}")
                    return True
                else:
                    logger.warning(f"上传失败，重试 {attempt + 1}/{self.retry_times}: {object_key}")

            except Exception as e:
                logger.error(f"上传异常，重试 {attempt + 1}/{self.retry_times}: {object_key}, 错误: {e}")

        logger.error(f"上传失败（已达最大重试次数）: {object_key}")
        return False

    def _upload_multipart(self, local_path: Path, object_key: str,
                         file_size: int, progress: Optional[ProgressTracker] = None) -> bool:
        """
        分片上传（大文件）

        Args:
            local_path: 本地文件路径
            object_key: 对象键名
            file_size: 文件大小
            progress: 进度跟踪器

        Returns:
            是否成功
        """
        # 计算分片数量
        total_parts = math.ceil(file_size / self.chunk_size)
        logger.info(f"分片上传: {object_key}, 分片数={total_parts}")

        # 检查断点续传
        task_id, upload_id, uploaded_parts = self._check_resume(
            local_path, object_key, file_size
        )

        # 如果没有upload_id，初始化分片上传
        if not upload_id:
            upload_id = self.client.initiate_multipart_upload(object_key, self.bucket)
            if not upload_id:
                logger.error(f"初始化分片上传失败: {object_key}")
                return False

            # 保存到数据库
            if self.resume_db and not task_id:
                task_id = self.resume_db.create_task(
                    str(local_path), object_key, self.bucket,
                    file_size, self.chunk_size, upload_id
                )
                self.resume_db.update_task_status(task_id, 'uploading', upload_id)

        # 已上传的分片集合
        uploaded_part_numbers = {part['PartNumber'] for part in uploaded_parts}

        # 生成待上传的分片任务
        upload_tasks = []
        for part_number in range(1, total_parts + 1):
            if part_number in uploaded_part_numbers:
                # 跳过已上传的分片
                offset = (part_number - 1) * self.chunk_size
                size = min(self.chunk_size, file_size - offset)
                if progress:
                    progress.update(size)
                continue

            offset = (part_number - 1) * self.chunk_size
            size = min(self.chunk_size, file_size - offset)

            upload_tasks.append({
                'part_number': part_number,
                'offset': offset,
                'size': size
            })

        logger.info(f"待上传分片: {len(upload_tasks)}/{total_parts}")

        # 并发上传分片
        parts = list(uploaded_parts)  # 已上传的分片
        failed_parts = []

        with ThreadPoolExecutor(max_workers=self.max_workers) as executor:
            futures = {
                executor.submit(
                    self._upload_part_with_retry,
                    local_path, object_key, upload_id,
                    task['part_number'], task['offset'], task['size'],
                    task_id
                ): task for task in upload_tasks
            }

            for future in as_completed(futures):
                task = futures[future]
                try:
                    result = future.result()
                    if result:
                        parts.append(result)
                        if progress:
                            progress.update(task['size'])
                        logger.debug(f"分片上传完成: Part {task['part_number']}/{total_parts}")
                    else:
                        failed_parts.append(task['part_number'])
                        logger.error(f"分片上传失败: Part {task['part_number']}/{total_parts}")

                except Exception as e:
                    failed_parts.append(task['part_number'])
                    logger.error(f"分片上传异常: Part {task['part_number']}/{total_parts}, 错误: {e}")

        # 检查是否所有分片都上传成功
        if failed_parts:
            logger.error(f"部分分片上传失败: {failed_parts}, 任务将保留以便续传")
            return False

        # 完成分片上传
        success = self.client.complete_multipart_upload(
            object_key, self.bucket, upload_id, parts
        )

        if success:
            # 清理数据库记录
            if self.resume_db and task_id:
                self.resume_db.update_task_status(task_id, 'completed')
            logger.info(f"分片上传完成: {object_key}")
            return True
        else:
            logger.error(f"完成分片上传失败: {object_key}")
            return False

    def _upload_part_with_retry(self, local_path: Path, object_key: str,
                                upload_id: str, part_number: int,
                                offset: int, size: int,
                                task_id: Optional[int] = None) -> Optional[Dict]:
        """
        上传单个分片（带重试）

        Args:
            local_path: 本地文件路径
            object_key: 对象键名
            upload_id: 上传ID
            part_number: 分片编号
            offset: 文件偏移量
            size: 分片大小
            task_id: 任务ID（用于断点续传）

        Returns:
            分片信息字典，失败返回None
        """
        for attempt in range(self.retry_times):
            try:
                result = self.client.upload_part(
                    local_path, object_key, self.bucket,
                    upload_id, part_number, offset, size
                )

                if result:
                    # 保存到数据库
                    if self.resume_db and task_id:
                        self.resume_db.save_part(
                            task_id, part_number, offset, size, result['ETag']
                        )
                    return result
                else:
                    logger.warning(f"分片上传失败，重试 {attempt + 1}/{self.retry_times}: "
                                 f"Part {part_number}")

            except Exception as e:
                logger.error(f"分片上传异常，重试 {attempt + 1}/{self.retry_times}: "
                           f"Part {part_number}, 错误: {e}")

        return None

    def _check_resume(self, local_path: Path, object_key: str,
                     file_size: int) -> tuple:
        """
        检查断点续传

        Args:
            local_path: 本地文件路径
            object_key: 对象键名
            file_size: 文件大小

        Returns:
            (task_id, upload_id, uploaded_parts)
        """
        if not self.resume_db:
            return None, None, []

        # 查询任务记录
        task = self.resume_db.get_task(str(local_path), object_key, self.bucket)

        if not task:
            return None, None, []

        task_id = task['id']
        upload_id = task['upload_id']
        status = task['status']

        # 检查任务状态
        if status == 'completed':
            logger.info(f"文件已上传: {object_key}")
            return task_id, None, []

        if status in ['pending', 'uploading', 'failed']:
            # 获取已上传的分片
            uploaded_parts = self.resume_db.get_uploaded_parts(task_id)

            # 转换为标准格式
            parts = [
                {'PartNumber': part['part_number'], 'ETag': part['etag']}
                for part in uploaded_parts
            ]

            logger.info(f"断点续传: {object_key}, 已上传 {len(parts)} 个分片")
            return task_id, upload_id, parts

        return None, None, []

    @staticmethod
    def _format_size(size: int) -> str:
        """格式化文件大小"""
        for unit in ['B', 'KB', 'MB', 'GB', 'TB']:
            if size < 1024.0:
                return f"{size:.2f} {unit}"
            size /= 1024.0
        return f"{size:.2f} PB"
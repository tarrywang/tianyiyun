"""
断点续传数据库模块
使用SQLite记录上传进度，支持断点续传
"""

import sqlite3
import logging
from pathlib import Path
from typing import Optional, List, Dict
from datetime import datetime, timedelta


logger = logging.getLogger(__name__)


class ResumeDatabase:
    """断点续传数据库"""

    def __init__(self, db_path: str = ".upload_resume.db"):
        """
        初始化数据库

        Args:
            db_path: 数据库文件路径
        """
        self.db_path = Path(db_path)
        self.conn: Optional[sqlite3.Connection] = None
        self._init_database()

    def _init_database(self):
        """初始化数据库表"""
        self.conn = sqlite3.connect(str(self.db_path))
        self.conn.row_factory = sqlite3.Row

        cursor = self.conn.cursor()

        # 创建上传任务表
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS upload_tasks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                local_path TEXT NOT NULL,
                object_key TEXT NOT NULL,
                bucket TEXT NOT NULL,
                upload_id TEXT,
                file_size INTEGER NOT NULL,
                chunk_size INTEGER NOT NULL,
                status TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(local_path, object_key, bucket)
            )
        ''')

        # 创建分片记录表
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS upload_parts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                task_id INTEGER NOT NULL,
                part_number INTEGER NOT NULL,
                offset INTEGER NOT NULL,
                size INTEGER NOT NULL,
                etag TEXT NOT NULL,
                uploaded_at TEXT NOT NULL,
                FOREIGN KEY (task_id) REFERENCES upload_tasks(id),
                UNIQUE(task_id, part_number)
            )
        ''')

        self.conn.commit()
        logger.info(f"数据库初始化完成: {self.db_path}")

    def create_task(self, local_path: str, object_key: str, bucket: str,
                    file_size: int, chunk_size: int, upload_id: str = None) -> int:
        """
        创建上传任务

        Args:
            local_path: 本地文件路径
            object_key: 对象键名
            bucket: 存储桶名称
            file_size: 文件大小
            chunk_size: 分片大小
            upload_id: 上传ID（分片上传）

        Returns:
            任务ID
        """
        cursor = self.conn.cursor()
        now = datetime.now().isoformat()

        try:
            cursor.execute('''
                INSERT INTO upload_tasks
                (local_path, object_key, bucket, upload_id, file_size, chunk_size, status, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ''', (local_path, object_key, bucket, upload_id, file_size, chunk_size, 'pending', now, now))

            self.conn.commit()
            task_id = cursor.lastrowid
            logger.debug(f"创建上传任务: ID={task_id}, {object_key}")
            return task_id

        except sqlite3.IntegrityError:
            # 任务已存在，返回现有任务ID
            cursor.execute('''
                SELECT id FROM upload_tasks
                WHERE local_path = ? AND object_key = ? AND bucket = ?
            ''', (local_path, object_key, bucket))

            row = cursor.fetchone()
            return row['id'] if row else None

    def get_task(self, local_path: str, object_key: str, bucket: str) -> Optional[Dict]:
        """
        获取上传任务

        Args:
            local_path: 本地文件路径
            object_key: 对象键名
            bucket: 存储桶名称

        Returns:
            任务信息字典，不存在返回None
        """
        cursor = self.conn.cursor()
        cursor.execute('''
            SELECT * FROM upload_tasks
            WHERE local_path = ? AND object_key = ? AND bucket = ?
        ''', (local_path, object_key, bucket))

        row = cursor.fetchone()
        return dict(row) if row else None

    def update_task_status(self, task_id: int, status: str, upload_id: str = None):
        """
        更新任务状态

        Args:
            task_id: 任务ID
            status: 状态（pending, uploading, completed, failed）
            upload_id: 上传ID（可选）
        """
        cursor = self.conn.cursor()
        now = datetime.now().isoformat()

        if upload_id:
            cursor.execute('''
                UPDATE upload_tasks
                SET status = ?, upload_id = ?, updated_at = ?
                WHERE id = ?
            ''', (status, upload_id, now, task_id))
        else:
            cursor.execute('''
                UPDATE upload_tasks
                SET status = ?, updated_at = ?
                WHERE id = ?
            ''', (status, now, task_id))

        self.conn.commit()
        logger.debug(f"更新任务状态: ID={task_id}, status={status}")

    def save_part(self, task_id: int, part_number: int, offset: int,
                  size: int, etag: str):
        """
        保存分片记录

        Args:
            task_id: 任务ID
            part_number: 分片编号
            offset: 文件偏移量
            size: 分片大小
            etag: ETag值
        """
        cursor = self.conn.cursor()
        now = datetime.now().isoformat()

        try:
            cursor.execute('''
                INSERT INTO upload_parts
                (task_id, part_number, offset, size, etag, uploaded_at)
                VALUES (?, ?, ?, ?, ?, ?)
            ''', (task_id, part_number, offset, size, etag, now))

            self.conn.commit()
            logger.debug(f"保存分片记录: Task={task_id}, Part={part_number}")

        except sqlite3.IntegrityError:
            # 分片已存在，更新ETag
            cursor.execute('''
                UPDATE upload_parts
                SET etag = ?, uploaded_at = ?
                WHERE task_id = ? AND part_number = ?
            ''', (etag, now, task_id, part_number))
            self.conn.commit()

    def get_uploaded_parts(self, task_id: int) -> List[Dict]:
        """
        获取已上传的分片列表

        Args:
            task_id: 任务ID

        Returns:
            分片列表
        """
        cursor = self.conn.cursor()
        cursor.execute('''
            SELECT * FROM upload_parts
            WHERE task_id = ?
            ORDER BY part_number
        ''', (task_id,))

        rows = cursor.fetchall()
        return [dict(row) for row in rows]

    def delete_task(self, task_id: int):
        """
        删除任务及其分片记录

        Args:
            task_id: 任务ID
        """
        cursor = self.conn.cursor()

        # 删除分片记录
        cursor.execute('DELETE FROM upload_parts WHERE task_id = ?', (task_id,))

        # 删除任务
        cursor.execute('DELETE FROM upload_tasks WHERE id = ?', (task_id,))

        self.conn.commit()
        logger.debug(f"删除任务: ID={task_id}")

    def cleanup_completed_tasks(self, days: int = 7):
        """
        清理已完成的任务记录

        Args:
            days: 保留天数
        """
        cursor = self.conn.cursor()
        cutoff_date = (datetime.now() - timedelta(days=days)).isoformat()

        # 获取要删除的任务ID
        cursor.execute('''
            SELECT id FROM upload_tasks
            WHERE status = 'completed' AND updated_at < ?
        ''', (cutoff_date,))

        task_ids = [row['id'] for row in cursor.fetchall()]

        if task_ids:
            # 删除分片记录
            cursor.execute(f'''
                DELETE FROM upload_parts
                WHERE task_id IN ({','.join('?' * len(task_ids))})
            ''', task_ids)

            # 删除任务
            cursor.execute(f'''
                DELETE FROM upload_tasks
                WHERE id IN ({','.join('?' * len(task_ids))})
            ''', task_ids)

            self.conn.commit()
            logger.info(f"清理已完成任务: {len(task_ids)} 个")

    def get_all_tasks(self, status: str = None) -> List[Dict]:
        """
        获取所有任务

        Args:
            status: 过滤状态（可选）

        Returns:
            任务列表
        """
        cursor = self.conn.cursor()

        if status:
            cursor.execute('SELECT * FROM upload_tasks WHERE status = ?', (status,))
        else:
            cursor.execute('SELECT * FROM upload_tasks')

        rows = cursor.fetchall()
        return [dict(row) for row in rows]

    def close(self):
        """关闭数据库连接"""
        if self.conn:
            self.conn.close()
            logger.debug("数据库连接已关闭")
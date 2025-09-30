"""
上传模块测试
"""

import pytest
from pathlib import Path
from unittest.mock import Mock, patch, MagicMock

from src.uploader import Uploader
from src.client import OOSClient
from src.database import ResumeDatabase


@pytest.fixture
def mock_client():
    """Mock OOS客户端"""
    client = Mock(spec=OOSClient)
    client.upload_file.return_value = True
    client.initiate_multipart_upload.return_value = "test-upload-id"
    client.upload_part.return_value = {'PartNumber': 1, 'ETag': 'test-etag'}
    client.complete_multipart_upload.return_value = True
    return client


@pytest.fixture
def mock_resume_db():
    """Mock 断点续传数据库"""
    db = Mock(spec=ResumeDatabase)
    db.get_task.return_value = None
    db.create_task.return_value = 1
    db.get_uploaded_parts.return_value = []
    return db


@pytest.fixture
def uploader(mock_client, mock_resume_db):
    """创建上传器实例"""
    return Uploader(
        client=mock_client,
        bucket="test-bucket",
        chunk_size=1024,
        multipart_threshold=512,
        max_workers=2,
        retry_times=2,
        resume_db=mock_resume_db
    )


def test_upload_small_file(uploader, mock_client, tmp_path):
    """测试小文件上传"""
    # 创建测试文件
    test_file = tmp_path / "test.txt"
    test_file.write_text("test content")

    file_info = {
        'local_path': test_file,
        'object_key': 'test.txt',
        'size': test_file.stat().st_size
    }

    # 执行上传
    result = uploader.upload_file(file_info)

    # 验证结果
    assert result is True
    mock_client.upload_file.assert_called_once()


def test_upload_large_file(uploader, mock_client, tmp_path):
    """测试大文件分片上传"""
    # 创建大于阈值的测试文件
    test_file = tmp_path / "large.txt"
    test_file.write_bytes(b"x" * 1024)

    file_info = {
        'local_path': test_file,
        'object_key': 'large.txt',
        'size': test_file.stat().st_size
    }

    # 执行上传
    result = uploader.upload_file(file_info)

    # 验证结果
    assert result is True
    mock_client.initiate_multipart_upload.assert_called_once()
    mock_client.complete_multipart_upload.assert_called_once()


def test_upload_with_retry(uploader, mock_client, tmp_path):
    """测试上传重试机制"""
    test_file = tmp_path / "test.txt"
    test_file.write_text("test content")

    file_info = {
        'local_path': test_file,
        'object_key': 'test.txt',
        'size': test_file.stat().st_size
    }

    # 模拟第一次失败，第二次成功
    mock_client.upload_file.side_effect = [False, True]

    # 执行上传
    result = uploader.upload_file(file_info)

    # 验证结果
    assert result is True
    assert mock_client.upload_file.call_count == 2


def test_upload_failure_after_retries(uploader, mock_client, tmp_path):
    """测试重试耗尽后上传失败"""
    test_file = tmp_path / "test.txt"
    test_file.write_text("test content")

    file_info = {
        'local_path': test_file,
        'object_key': 'test.txt',
        'size': test_file.stat().st_size
    }

    # 模拟所有重试都失败
    mock_client.upload_file.return_value = False

    # 执行上传
    result = uploader.upload_file(file_info)

    # 验证结果
    assert result is False
    assert mock_client.upload_file.call_count == uploader.retry_times
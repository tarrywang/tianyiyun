#!/usr/bin/env python3
"""
天翼云对象存储上传工具
支持大文件分片上传、文件夹递归上传、断点续传
"""

import argparse
import logging
import sys
from pathlib import Path

from src.config import Config
from src.client import OOSClient
from src.scanner import FileScanner
from src.uploader import Uploader
from src.database import ResumeDatabase
from src.progress import ProgressTracker


def setup_logging(log_level: str, log_file: str = None):
    """
    配置日志

    Args:
        log_level: 日志级别
        log_file: 日志文件路径
    """
    log_format = '%(asctime)s - %(name)s - %(levelname)s - %(message)s'

    handlers = [logging.StreamHandler(sys.stdout)]

    if log_file:
        handlers.append(logging.FileHandler(log_file, encoding='utf-8'))

    logging.basicConfig(
        level=getattr(logging, log_level.upper()),
        format=log_format,
        handlers=handlers
    )


def main():
    """主函数"""
    parser = argparse.ArgumentParser(
        description='天翼云对象存储上传工具',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  # 上传单个文件
  python main.py /path/to/file.txt

  # 上传文件夹（保留目录结构）
  python main.py /path/to/folder

  # 指定对象键名前缀
  python main.py /path/to/folder --prefix backup/2024/

  # 使用自定义配置文件
  python main.py /path/to/folder --config custom_config.yaml

  # 禁用断点续传
  python main.py /path/to/folder --no-resume

  # 清理已完成的上传记录
  python main.py --cleanup
        """
    )

    parser.add_argument(
        'path',
        nargs='?',
        help='要上传的文件或文件夹路径'
    )

    parser.add_argument(
        '--config', '-c',
        default='config/config.yaml',
        help='配置文件路径（默认: config/config.yaml）'
    )

    parser.add_argument(
        '--prefix', '-p',
        default='',
        help='对象键名前缀'
    )

    parser.add_argument(
        '--bucket', '-b',
        help='存储桶名称（覆盖配置文件）'
    )

    parser.add_argument(
        '--no-resume',
        action='store_true',
        help='禁用断点续传'
    )

    parser.add_argument(
        '--cleanup',
        action='store_true',
        help='清理已完成的上传记录'
    )

    parser.add_argument(
        '--cleanup-days',
        type=int,
        default=7,
        help='清理记录的保留天数（默认: 7）'
    )

    parser.add_argument(
        '--log-level',
        choices=['DEBUG', 'INFO', 'WARNING', 'ERROR', 'CRITICAL'],
        help='日志级别（覆盖配置文件）'
    )

    parser.add_argument(
        '--log-file',
        help='日志文件路径（覆盖配置文件）'
    )

    args = parser.parse_args()

    # 加载配置
    try:
        config = Config(args.config)
    except Exception as e:
        print(f"加载配置失败: {e}", file=sys.stderr)
        return 1

    # 配置日志
    log_level = args.log_level or config.log_level
    log_file = args.log_file or config.log_file
    setup_logging(log_level, log_file)

    logger = logging.getLogger(__name__)
    logger.info("=" * 60)
    logger.info("天翼云对象存储上传工具启动")
    logger.info("=" * 60)

    # 清理模式
    if args.cleanup:
        if not config.resume_enabled:
            logger.warning("断点续传未启用，无需清理")
            return 0

        try:
            db = ResumeDatabase(config.database_path)
            db.cleanup_completed_tasks(args.cleanup_days)
            db.close()
            logger.info(f"清理完成（保留 {args.cleanup_days} 天内的记录）")
            return 0
        except Exception as e:
            logger.error(f"清理失败: {e}")
            return 1

    # 检查路径参数
    if not args.path:
        parser.print_help()
        return 1

    upload_path = Path(args.path)
    if not upload_path.exists():
        logger.error(f"路径不存在: {upload_path}")
        return 1

    # 获取存储桶名称
    bucket = args.bucket or config.bucket

    try:
        # 初始化OOS客户端
        client = OOSClient(
            access_key=config.access_key,
            secret_key=config.secret_key,
            endpoint=config.endpoint,
            region=config.region,
            timeout=config.timeout
        )

        # 初始化断点续传数据库
        resume_db = None
        if config.resume_enabled and not args.no_resume:
            resume_db = ResumeDatabase(config.database_path)
            logger.info("断点续传已启用")
        else:
            logger.info("断点续传已禁用")

        # 扫描文件
        logger.info(f"扫描文件: {upload_path}")
        scanner = FileScanner(upload_path, preserve_structure=True)

        file_count = scanner.count_files()
        total_size = scanner.calculate_total_size()

        logger.info(f"扫描完成: 共 {file_count} 个文件, 总大小 {format_size(total_size)}")

        if file_count == 0:
            logger.warning("没有找到可上传的文件")
            return 0

        # 初始化上传管理器
        uploader = Uploader(
            client=client,
            bucket=bucket,
            chunk_size=config.chunk_size,
            multipart_threshold=config.multipart_threshold,
            max_workers=config.max_workers,
            retry_times=config.retry_times,
            resume_db=resume_db
        )

        # 上传文件
        success_count = 0
        fail_count = 0

        with ProgressTracker(total_size, desc="总进度") as progress:
            for file_info in scanner.scan(args.prefix):
                logger.info(f"上传: {file_info['object_key']}")

                success = uploader.upload_file(file_info, progress)

                if success:
                    success_count += 1
                else:
                    fail_count += 1

        # 输出统计信息
        logger.info("=" * 60)
        logger.info(f"上传完成: 成功 {success_count} 个, 失败 {fail_count} 个")
        logger.info("=" * 60)

        # 关闭数据库
        if resume_db:
            resume_db.close()

        return 0 if fail_count == 0 else 1

    except KeyboardInterrupt:
        logger.warning("用户中断上传")
        return 130

    except Exception as e:
        logger.error(f"上传失败: {e}", exc_info=True)
        return 1


def format_size(size: int) -> str:
    """格式化文件大小"""
    for unit in ['B', 'KB', 'MB', 'GB', 'TB']:
        if size < 1024.0:
            return f"{size:.2f} {unit}"
        size /= 1024.0
    return f"{size:.2f} PB"


if __name__ == '__main__':
    sys.exit(main())
"""关闭服务后的 SQLite 备份。不能用旧备份替换当前项目。"""
import logging

from vivian_agent.infrastructure.recovery import checkpoint
from vivian_agent.infrastructure.storage import DB, SQLiteRepository


def close_workbench(wb):
    """停止接单和事件订阅。仍有任务、锁冲突或文件未校验时保留上次快照。"""
    turns = wb.turns
    turns.shutdown()
    repo = wb.records.repository
    if not isinstance(repo, SQLiteRepository) or repo.path != wb.root / DB:
        return None
    logger = logging.getLogger("fusion.workspace")
    with turns.lock:
        busy = any(not job.done for _, runtime in turns.registry.values() for job in runtime.jobs.values())
    if busy or not wb.notes.write_lock.acquire(timeout=1):
        logger.warning("workspace_checkpoint_skipped_busy")
        return None
    try:
        with turns.store.lock:
            return checkpoint(repo)
    except Exception as exc:
        logger.error("workspace_checkpoint_failed %s", type(exc).__name__)
        return None
    finally:
        wb.notes.write_lock.release()

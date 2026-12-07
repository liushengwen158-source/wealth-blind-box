# 所有测试共用一个临时数据库。
#
# 为什么要有这个文件：以前每个测试文件在自己的开头改 db.数据库文件 再 import main。
# 但 pytest 会先把所有测试文件都 import 一遍，后 import 的那个会把路径改成新文件，
# 而 main 只在第一次 import 时建表 —— 结果就是后面那个文件的所有用例都报
# 「no such table」。测试改成两份文件后就撞上了，所以把库路径收到这里统一设一次。
import pathlib
import tempfile

import pytest

import db

db.数据库文件 = pathlib.Path(tempfile.mkdtemp(prefix="wb_test_")) / "t.db"
db.初始化()


@pytest.fixture(autouse=True)
def _恢复兜底行情():
    """单测直接改 行情表 构造价格；每个用例开始前把回放和报价恢复成固定值。"""
    import main as S

    S.行情服务.engine.reset()
    S.回合事件id = []
    S.行情表.clear()
    S.行情表.update({
        "600030": {"name": "中信证券", "last": 2450, "prevClose": 2450,
                   "limitUp": 2695, "limitDown": 2205},
        "601688": {"name": "华泰证券", "last": 1830, "prevClose": 1830,
                   "limitUp": 2013, "limitDown": 1647},
    })
    yield

import os
import subprocess
import sys
import unittest
from pathlib import Path

SRC = Path(__file__).parent.parent / 'src'


class ImportTest(unittest.TestCase):
    def test_builtin_handlers_registered_on_import(self):
        """仅导入 rtzip 就应注册内置压缩算法处理器。"""
        env = os.environ.copy()
        env['PYTHONPATH'] = os.pathsep.join(
            filter(None, (str(SRC), env.get('PYTHONPATH'))),
        )
        code = (
            'from rtzip.algorithm_register import algorithm_mapping\n'
            'assert 0 in algorithm_mapping\n'
            'assert 8 in algorithm_mapping\n'
            'assert 12 in algorithm_mapping\n'
            'assert 14 in algorithm_mapping\n'
        )
        subprocess.run([sys.executable, '-c', code], check=True, env=env)

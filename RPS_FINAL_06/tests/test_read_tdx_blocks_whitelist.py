#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import os
import tempfile
import unittest

from read_tdx_blocks import load_rps_board_codes_from_tdxzs3


class TestTdxzs3Whitelist(unittest.TestCase):
    def test_load_from_minimal_cfg(self) -> None:
        # name|code|type|t1|t2|block — type 2=hy, 4=gn, 12=yjhy
        content = (
            "行业甲|880100|2|||880100\n"
            "概念乙|881200|4|||881200\n"
            " junk |bad|3||| \n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            fp = os.path.join(tmp, "tdxzs3.cfg")
            with open(fp, "w", encoding="gbk") as f:
                f.write(content)
            got = load_rps_board_codes_from_tdxzs3(tmp, block_types=("hy", "gn"))
            self.assertEqual(got, {"880100", "881200"})


if __name__ == "__main__":
    unittest.main()

# Copyright (C) 2026 jpkrajewski

import check_new_constants

new_constants = check_new_constants.new_constants

DIFF = """\
diff --git a/src/ofmhelpers/links/bouncy.py b/src/ofmhelpers/links/bouncy.py
--- a/src/ofmhelpers/links/bouncy.py
+++ b/src/ofmhelpers/links/bouncy.py
@@ -30,0 +31,4 @@ logger = logging.getLogger(__name__)
+_NOT_FOUND = 404
+_QUOTA_CODES: frozenset[str] = frozenset({"TOTAL_LINK_LIMIT_REACHED"})
+    INDENTED = 1
+Payload = dict[str, int]
diff --git a/tests/unit/test_x.py b/tests/unit/test_x.py
--- a/tests/unit/test_x.py
+++ b/tests/unit/test_x.py
@@ -1,0 +2,1 @@
+FANVUE = "https://www.fanvue.com/x"
"""


def test_only_new_module_level_constants_under_src_are_named_with_their_line():
    [status, codes] = new_constants(DIFF)

    assert (status.line, status.name) == (31, "_NOT_FOUND")
    assert (codes.line, codes.name) == (32, "_QUOTA_CODES")
    assert status.message().startswith("src/ofmhelpers/links/bouncy.py:31: _NOT_FOUND")


def test_a_comparison_or_an_empty_diff_is_no_constant():
    comparison = "+++ b/src/ofmhelpers/x.py\n@@ -1,0 +1,1 @@\n+X == 1\n"

    assert new_constants(comparison) == []
    assert new_constants("") == []

---
name: test-first
description: Write a test that fails on the old code, then make it pass
---
Before a fix: write one test that shows the wrong behaviour and run it. It must fail now.
Then make the smallest change that passes it, run the test again, and run the tests of the files you touched.
If the test passes before the change, it does not test the fix: rewrite it.

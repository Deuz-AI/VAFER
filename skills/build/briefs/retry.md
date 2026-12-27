## {{heading}}

The first one failed: {{reason}}
Its log is {{log}}. Read the end first. The edits it left are still in the files above.
Correct the version that is committed as {{first}}. The gate compares with it, so your test has to fail on it, unless only the tests need work. An independent review rejected it: {{found}}

Reproduce the failure, follow it to the first place where expected and actual differ, and check one explanation at a time. Write a failing test for the cause before the smallest fix. vafer:debug describes this way of working; start no workflow for it.
Keep what the first attempt got right. When the reason says that the test passes without the change, the code may be fine and the test is what needs work.
Write the cause, how you know it and the test result into {{debug}} in a few lines. It is the only extra file you may write.
If you cannot reproduce or explain the failure, record it as blocked instead of guessing.

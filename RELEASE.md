Import saved sessions from the current MobaXterm profile into the shared connection file.

- Preview personal SSH/RDP sessions and configured local shared session files, or select an INI/session file manually.
- Choose **Overwrite current list** or **Import missing connections only**.
- When both the IP and key filename match, choose **Keep existing**, **Use Moba information**, or **Keep both**. The key directory does not affect that comparison.
- Review name collisions separately; keeping both adds a suffix only when needed. Cancelling leaves the original list intact.
- Verify source/shared file snapshots before applying and retain the previous input for recovery.
- Importing connection paths never authorizes new key uploads; key sharing requires a separate choice.

MobaXterm source files remain unchanged. Import does not close MobaXterm, connect to servers, or publish sessions back to it automatically. The shared document remains compatible with FoldTerm.

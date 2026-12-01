# Jarvis OS — Security Baseline

- **Secrets:** Fernet AES шифрование в `SecretStore` (`state/.secret_key`).
- **Permissions:** Уровни доступа `readonly`, `safe`, `full` (планируется расширение до `L0-L5`).
- **Approvals:** `ApprovalManager` для чувствительных операций.
- **Открытые риски:** Необходима программная изоляция Shell Runner и единый контроль Prompt Injection для всех внешних источников.

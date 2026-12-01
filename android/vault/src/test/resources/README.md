# Vault compatibility fixture

`computer.vault` is a synthetic desktop-created vault used by Android tests to verify cross-platform decoding, recovery, and invalid-data handling. Its test passphrase and recovery phrase are intentionally present in test source.

Keep this fixture when cleaning the repository. It is test input, not a build artifact or a user's saved vault. Never replace it with personal password data.

# Passphrase policy vectors

`passphrase_policy_vectors.json` holds the common-password list, limits, and expected strength estimates shared by `random_password_generator.py` (desktop) and `PassphrasePolicy.kt` (Android). Both test suites read it, so the two implementations cannot drift apart. When the rules change, change both implementations and regenerate the expected values from Python.

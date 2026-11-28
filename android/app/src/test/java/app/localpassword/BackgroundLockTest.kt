package app.localpassword

import app.localpassword.BackgroundLock.Action
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Test

class BackgroundLockTest {
    @Test fun anUnlockedVaultLocksEvenWithoutAppLock() {
        assertEquals(Action.LOCK_VAULT, BackgroundLock.action(appLockEnabled = false, appLocked = false, vaultUnlocked = true))
    }

    @Test fun nothingToLockWhenTheVaultIsClosedAndAppLockIsOff() {
        assertEquals(Action.NONE, BackgroundLock.action(appLockEnabled = false, appLocked = false, vaultUnlocked = false))
    }

    @Test fun appLockStillLocksTheWholeApp() {
        assertEquals(Action.LOCK_APP, BackgroundLock.action(appLockEnabled = true, appLocked = false, vaultUnlocked = true))
        assertEquals(Action.LOCK_APP, BackgroundLock.action(appLockEnabled = true, appLocked = false, vaultUnlocked = false))
    }

    @Test fun anAlreadyLockedAppIsLeftAlone() {
        assertEquals(Action.NONE, BackgroundLock.action(appLockEnabled = true, appLocked = true, vaultUnlocked = false))
    }

    @Test fun defaultsKeepAppLockImmediateAndGiveVaultLockFiveMinutes() {
        assertEquals(0, BackgroundLock.delaySeconds(stored = null, appLockEnabled = true))
        assertEquals(300, BackgroundLock.delaySeconds(stored = null, appLockEnabled = false))
    }

    @Test fun aChosenDelayWins() {
        for (seconds in BackgroundLock.OPTIONS) {
            assertEquals(seconds, BackgroundLock.delaySeconds(stored = seconds, appLockEnabled = false))
            assertEquals(seconds, BackgroundLock.delaySeconds(stored = seconds, appLockEnabled = true))
        }
    }

    @Test fun anUnknownStoredDelayFallsBackToTheDefault() {
        assertEquals(300, BackgroundLock.delaySeconds(stored = 42, appLockEnabled = false))
        assertEquals(0, BackgroundLock.delaySeconds(stored = -1, appLockEnabled = true))
    }
}

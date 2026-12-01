package app.localpassword

import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertNotEquals
import org.junit.jupiter.api.Assertions.assertNull
import org.junit.jupiter.api.Test

class PendingAutofillSavesTest {
    private fun save(password: String) = PendingAutofillSave(AutofillOrigin("com.android.chrome", "shop.example", true), "ana", password)

    @Test
    fun aLoginIsReadWithItsTokenUntilRemoved() {
        val token = PendingAutofillSaves.put(save("pw-1"), now = 1_000)
        assertNull(PendingAutofillSaves.get("not-the-token", now = 1_000))
        assertEquals("pw-1", PendingAutofillSaves.get(token, now = 2_000)?.password)
        assertEquals("pw-1", PendingAutofillSaves.get(token, now = 2_000)?.password)
        PendingAutofillSaves.remove(token)
        assertNull(PendingAutofillSaves.get(token, now = 2_000))
        assertNull(PendingAutofillSaves.get(null))
    }

    @Test
    fun unclaimedLoginsExpire() {
        val token = PendingAutofillSaves.put(save("pw-2"), now = 0)
        assertNull(PendingAutofillSaves.get(token, now = PendingAutofillSaves.TTL_MS + 1))
    }

    @Test
    fun onlyTheNewestFewAreKept() {
        val tokens = (1..6).map { PendingAutofillSaves.put(save("pw-$it"), now = 5_000) }
        assertNotEquals(tokens[0], tokens[1])
        assertNull(PendingAutofillSaves.get(tokens[0], now = 5_000))
        assertEquals("pw-6", PendingAutofillSaves.get(tokens[5], now = 5_000)?.password)
    }
}

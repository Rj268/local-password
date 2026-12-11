package app.localpassword

import org.junit.jupiter.api.AfterEach
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertNull
import org.junit.jupiter.api.Test

class PasskeySessionsTest {
    @AfterEach
    fun clear() = PasskeySessions.clear()

    @Test
    fun aSessionAnswersOnceWithThePickedPasskey() {
        val token = PasskeySessions.put(mapOf("a" to "{\"id\":\"a\"}", "b" to "{\"id\":\"b\"}"), now = 1_000)
        assertNull(PasskeySessions.take(token, "c", now = 2_000))
        // Asking for one that is not there still ends the session.
        assertNull(PasskeySessions.take(token, "b", now = 2_000))

        val again = PasskeySessions.put(mapOf("b" to "{\"id\":\"b\"}"), now = 3_000)
        assertEquals("{\"id\":\"b\"}", PasskeySessions.take(again, "b", now = 4_000))
        assertNull(PasskeySessions.take(again, "b", now = 4_000))
    }

    @Test
    fun sessionsExpire() {
        val token = PasskeySessions.put(mapOf("a" to "x"), now = 0)
        assertNull(PasskeySessions.take(token, "a", now = PasskeySessions.TTL_MS + 1))
        assertNull(PasskeySessions.take(null, "a"))
        // A clock that went backwards does not keep a session alive.
        val back = PasskeySessions.put(mapOf("a" to "x"), now = 10_000)
        assertNull(PasskeySessions.take(back, "a", now = 9_000))
    }

    @Test
    fun onlyAFewAreKept() {
        val tokens = (0 until 5).map { PasskeySessions.put(mapOf("a" to "$it"), now = 100) }
        assertNull(PasskeySessions.take(tokens[0], "a", now = 100))
        assertEquals("4", PasskeySessions.take(tokens[4], "a", now = 100))
    }
}

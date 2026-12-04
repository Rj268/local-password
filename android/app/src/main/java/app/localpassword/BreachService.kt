package app.localpassword

import java.io.ByteArrayOutputStream
import java.io.IOException
import java.net.HttpURLConnection
import java.net.SocketTimeoutException
import java.net.URL
import javax.net.ssl.HttpsURLConnection

/** Why one range request failed; [messageId] is a string resource. */
class BreachProblem(val messageId: Int) : IOException()

/**
 * The only code on Android that calls the breach service, and only when the person asks. It sends the 5-character
 * prefix of a SHA-1 hash and nothing else: no cookies, no account, no device identifier.
 */
object BreachService {
    private const val TIMEOUT_MS = 15_000
    private const val USER_AGENT = "LocalPassword"

    fun fetchRange(prefix: String): String {
        require(BreachCheck.validPrefix(prefix))
        val connection = URL(BreachCheck.RANGE_URL + prefix.uppercase()).openConnection() as HttpsURLConnection
        try {
            connection.requestMethod = "GET"
            connection.instanceFollowRedirects = false
            connection.useCaches = false
            connection.connectTimeout = TIMEOUT_MS
            connection.readTimeout = TIMEOUT_MS
            connection.setRequestProperty("User-Agent", USER_AGENT)
            // Every answer is padded to a similar size, so its length does not hint at the prefix.
            connection.setRequestProperty("Add-Padding", "true")
            val code = try {
                connection.responseCode
            } catch (_: SocketTimeoutException) {
                throw BreachProblem(R.string.breach_timed_out)
            } catch (_: IOException) {
                throw BreachProblem(R.string.breach_unreachable)
            }
            if (code != HttpURLConnection.HTTP_OK) throw BreachProblem(R.string.breach_request_failed)
            val body = ByteArrayOutputStream()
            try {
                connection.inputStream.use { input ->
                    val buffer = ByteArray(16 * 1024)
                    while (true) {
                        val read = input.read(buffer)
                        if (read < 0) break
                        body.write(buffer, 0, read)
                        if (body.size() > BreachCheck.MAX_RANGE_BYTES) throw BreachProblem(R.string.breach_unexpected_answer)
                    }
                }
            } catch (problem: BreachProblem) {
                throw problem
            } catch (_: SocketTimeoutException) {
                throw BreachProblem(R.string.breach_timed_out)
            } catch (_: IOException) {
                throw BreachProblem(R.string.breach_unreachable)
            }
            return body.toString(Charsets.UTF_8.name())
        } finally {
            connection.disconnect()
        }
    }
}

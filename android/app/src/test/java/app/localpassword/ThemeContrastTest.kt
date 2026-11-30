package app.localpassword

import androidx.compose.material3.ColorScheme
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.luminance
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Test

class ThemeContrastTest {
    private fun contrast(a: Color, b: Color): Double {
        val (lighter, darker) = listOf(a.luminance().toDouble(), b.luminance().toDouble()).sortedDescending()
        return (lighter + 0.05) / (darker + 0.05)
    }

    private fun failingPairs(name: String, scheme: ColorScheme): List<String> {
        val pairs = mutableListOf(
            "onPrimary/primary" to (scheme.onPrimary to scheme.primary),
            "onPrimaryContainer/primaryContainer" to (scheme.onPrimaryContainer to scheme.primaryContainer),
            "onSecondary/secondary" to (scheme.onSecondary to scheme.secondary),
            "onSecondaryContainer/secondaryContainer" to (scheme.onSecondaryContainer to scheme.secondaryContainer),
            "onError/error" to (scheme.onError to scheme.error),
        )
        val surfaces = mapOf(
            "background" to scheme.background,
            "surface" to scheme.surface,
            "surfaceVariant" to scheme.surfaceVariant,
            "surfaceContainerLow" to scheme.surfaceContainerLow,
            "surfaceContainer" to scheme.surfaceContainer,
            "surfaceContainerHigh" to scheme.surfaceContainerHigh,
            "surfaceContainerHighest" to scheme.surfaceContainerHighest,
        )
        val texts = mapOf(
            "onSurface" to scheme.onSurface,
            "onSurfaceVariant" to scheme.onSurfaceVariant,
            "primary" to scheme.primary,
            "error" to scheme.error,
        )
        for ((surfaceName, surface) in surfaces) {
            for ((textName, text) in texts) pairs += "$textName/$surfaceName" to (text to surface)
        }
        return pairs.filter { (_, colors) -> contrast(colors.first, colors.second) < 4.5 }
            .map { (label, colors) -> "$name $label %.2f".format(contrast(colors.first, colors.second)) }
    }

    @Test fun lightThemeTextMeetsWcagAa() {
        assertEquals(emptyList<String>(), failingPairs("light", EmeraldLight))
    }

    @Test fun darkThemeTextMeetsWcagAa() {
        assertEquals(emptyList<String>(), failingPairs("dark", EmeraldDark))
    }
}

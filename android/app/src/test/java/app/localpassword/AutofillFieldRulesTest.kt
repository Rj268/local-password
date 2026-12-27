package app.localpassword

import org.junit.jupiter.api.Assertions.*
import org.junit.jupiter.api.Test

class AutofillFieldRulesTest {
    @Test fun uriIsNotNumericPassword() {
        assertFalse(AutofillFieldRules.isPassword(0x11, emptyList()))
        assertTrue(AutofillFieldRules.isPassword(0x12, emptyList()))
    }

    @Test fun recognizesExistingPasswordFields() {
        assertTrue(AutofillFieldRules.isPassword(0x81, emptyList()))
        assertTrue(AutofillFieldRules.isPassword(0xe1, emptyList()))
        assertTrue(AutofillFieldRules.isPassword(0, listOf("password")))
    }

    @Test fun doesNotFillNewPasswordOrOtpFields() {
        assertFalse(AutofillFieldRules.isPassword(0x81, listOf("newPassword")))
        assertFalse(AutofillFieldRules.isPassword(2, listOf("smsOTPCode")))
        assertFalse(AutofillFieldRules.isUsername(1, listOf("newUsername")))
    }

    @Test fun detectsEmailWithoutHintsAndAvoidsPasswordAsUsername() {
        assertTrue(AutofillFieldRules.isUsername(0x21, emptyList()))
        assertTrue(AutofillFieldRules.isUsername(0xd1, emptyList()))
        assertFalse(AutofillFieldRules.isUsername(0x81, listOf("username")))
        assertFalse(AutofillFieldRules.isUsername(1, listOf("userAddress")))
    }

    private fun username(id: String, domain: String?) = ScreenField(id, 0x21, emptyList(), domain)

    private fun password(id: String, domain: String?) = ScreenField(id, 0x81, emptyList(), domain)

    private fun newPassword(id: String, domain: String?) = ScreenField(id, 0x81, listOf("newPassword"), domain)

    @Test fun onlyTheUsernameFieldOfThePasswordsWebsiteIsUsed() {
        val page = listOf(username("other", "evil.example"), username("own", "bank.example"), password("pw", "Bank.example"))
        val form = AutofillFieldRules.signInForm(page)
        assertEquals("Bank.example", form.domain)
        assertEquals(listOf("own", "own", "pw"), listOf(form.username?.id, form.saveUsername?.id, form.password?.id))
        val framed = AutofillFieldRules.signInForm(listOf(username("other", "evil.example"), password("pw", "bank.example")))
        assertNull(framed.username)
        assertNull(framed.saveUsername)
        assertEquals("bank.example", framed.domain)
    }

    @Test fun aNewPasswordOfAnotherWebsiteIsNotSavedForThisOne() {
        val form = AutofillFieldRules.signInForm(listOf(newPassword("other", "evil.example"), password("pw", "bank.example")))
        assertEquals("pw", form.password?.id)
        assertNull(form.newPassword)
        val signUp = AutofillFieldRules.signInForm(listOf(username("name", "shop.example"), newPassword("new", "shop.example")))
        assertEquals(listOf("name", "new", "shop.example"), listOf(signUp.saveUsername?.id, signUp.newPassword?.id, signUp.domain))
        assertNull(signUp.password)
    }

    @Test fun appsWithoutAWebsiteAndPagesWithOnlyAUsernameStillWork() {
        val app = AutofillFieldRules.signInForm(listOf(username("name", null), password("pw", null)))
        assertEquals(listOf("name", "pw", null), listOf(app.username?.id, app.password?.id, app.domain))
        val first = AutofillFieldRules.signInForm(listOf(username("name", "shop.example")))
        assertEquals(listOf("name", null, "shop.example"), listOf(first.username?.id, first.password?.id, first.domain))
        assertEquals(SignInForm<String>(null, null, null, null, null), AutofillFieldRules.signInForm(emptyList<ScreenField<String>>()))
    }

    @Test fun signUpFieldsAreSavedButNotFilled() {
        assertTrue(AutofillFieldRules.isNewPassword(listOf("newPassword")))
        assertTrue(AutofillFieldRules.isNewPassword(listOf("new-password")))
        assertFalse(AutofillFieldRules.isNewPassword(listOf("password")))
        assertTrue(AutofillFieldRules.isSaveUsername(1, listOf("newUsername")))
        assertTrue(AutofillFieldRules.isSaveUsername(0x21, emptyList()))
        assertFalse(AutofillFieldRules.isSaveUsername(0x81, listOf("newUsername")))
        assertFalse(AutofillFieldRules.isSaveUsername(1, listOf("newPassword", "newUsername")))
    }
}

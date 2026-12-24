package com.elvigilante.orpheus

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.*
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.DialogProperties
import androidx.compose.ui.window.SecureFlagPolicy

// Apple has no page that would do, so these two ask here. No screenshots, and nothing typed is saved:
// `remember`, not `rememberSaveable`, which Android writes to disk.
private val SECRET = DialogProperties(dismissOnClickOutside = false, securePolicy = SecureFlagPolicy.SecureOn)

@Composable
fun AppleSignIn(onClose: () -> Unit) {
    var email by remember { mutableStateOf("") }
    var password by remember { mutableStateOf("") }
    AlertDialog(
        onDismissRequest = onClose,
        properties = SECRET,
        title = { Text(t("Entrar en Apple Music", "Sign in to Apple Music")) },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text(t("La contraseña solo se usa para entrar en Apple. Esta app no la guarda. El teléfono contará como un dispositivo de tu cuenta.",
                    "The password is only used to sign in to Apple. This app does not keep it. The phone will count as a device of your account."))
                OutlinedTextField(email, { email = it }, singleLine = true, label = { Text(t("Correo", "Email")) },
                    keyboardOptions = KeyboardOptions(autoCorrectEnabled = false, keyboardType = KeyboardType.Email))
                OutlinedTextField(password, { password = it }, singleLine = true, label = { Text(t("Contraseña", "Password")) },
                    visualTransformation = PasswordVisualTransformation(),
                    keyboardOptions = KeyboardOptions(autoCorrectEnabled = false, keyboardType = KeyboardType.Password))
            }
        },
        confirmButton = { TextButton(enabled = email.isNotBlank() && password.isNotEmpty(), onClick = {
            Engine.signIn("applemusic", email.trim() + "\n" + password)
            onClose()
        }) { Text(t("Entrar", "Sign in")) } },
        dismissButton = { TextButton(onClick = onClose) { Text(t("Cancelar", "Cancel")) } },
    )
}

@Composable
fun AppleCode() {
    var code by remember { mutableStateOf("") }
    AlertDialog(
        onDismissRequest = {},  // the phone may show Apple's code on top: leaving is only with Cancel
        properties = SECRET,
        title = { Text(t("Código de Apple", "Apple code")) },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text(t("Apple mandó un código a tus dispositivos o a tu teléfono. Escríbelo aquí. Tienes cinco minutos.",
                    "Apple sent a code to your devices or your phone number. Type it here. You have five minutes."))
                OutlinedTextField(code, { code = it.filter(Char::isDigit).take(8) }, singleLine = true, label = { Text(t("Código", "Code")) },
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.NumberPassword))
            }
        },
        confirmButton = { TextButton(enabled = code.length >= 4, onClick = { Engine.giveCode(code) }) { Text(t("Seguir", "Continue")) } },
        dismissButton = { TextButton(onClick = { Engine.giveCode("") }) { Text(t("Cancelar", "Cancel")) } },
    )
}

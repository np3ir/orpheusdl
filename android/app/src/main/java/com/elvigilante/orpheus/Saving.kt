package com.elvigilante.orpheus

import android.content.Context
import android.content.Intent
import android.net.Uri
import android.provider.DocumentsContract
import java.io.File

/** Where and how songs are saved, as the owner chose. The names of the choices are those of naming.py. */
object Saving {
    const val DEFAULT = "Music/OrpheusDL"
    private const val PHONE_FILES = "com.android.externalstorage.documents"  // the phone's own memory and its cards

    private fun memory(context: Context) = context.getSharedPreferences("screen", Context.MODE_PRIVATE)

    fun folders(context: Context) = memory(context).getString("folders", null).orEmpty()
    fun names(context: Context) = memory(context).getString("names", null).orEmpty()
    fun setNaming(context: Context, folders: String, names: String) =
        memory(context).edit().putString("folders", folders).putString("names", names).apply()

    /** The chosen folder, or null for the usual one. */
    fun tree(context: Context): Uri? = memory(context).getString("save_tree", null)?.let(Uri::parse)

    /** False when it is not a folder of the phone (a cloud, for instance). The permission of the earlier
     *  folders is kept: that is how their songs are still recognised. */
    fun setTree(context: Context, tree: Uri?): Boolean {
        if (tree != null) {
            if (tree.authority != PHONE_FILES) return false
            context.contentResolver.takePersistableUriPermission(tree,
                Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_GRANT_WRITE_URI_PERMISSION)
        }
        memory(context).edit().putString("save_tree", tree?.toString()).apply()
        return true
    }

    fun label(context: Context): String {
        val (volume, path) = split(DocumentsContract.getTreeDocumentId(tree(context) ?: return DEFAULT))
        return if (volume == "primary") path else (t("Tarjeta SD", "SD card") + "/$path").trimEnd('/')
    }

    /** 'primary:Music/Mine' or '12AB-34CD:Mine' */
    private fun split(id: String): Pair<String, String> {
        val path = id.substringAfter(':', "")
        return if (id.startsWith("home:")) "primary" to "Documents/$path".trimEnd('/') else id.substringBefore(':') to path
    }

    /** The real path of a document, only to ask about it. */
    fun file(id: String): File {
        val (volume, path) = split(id)
        return File(if (volume == "primary") "/storage/emulated/0" else "/storage/$volume", path)
    }

    /** Free bytes where songs are saved, or null when Android does not say. */
    fun free(context: Context): Long? =
        tree(context)?.let { file(DocumentsContract.getTreeDocumentId(it).substringBefore(':') + ":").usableSpace }?.takeIf { it > 0 }
}

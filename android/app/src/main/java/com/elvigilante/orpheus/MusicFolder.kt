package com.elvigilante.orpheus

import android.content.ContentValues
import android.content.Context
import android.media.MediaScannerConnection
import android.net.Uri
import android.provider.DocumentsContract
import android.provider.MediaStore
import java.io.File

private const val ROOM = 1_000_000_000L  // stop before a card is completely full, as with the phone

/** Where songs end up: the phone's Music folder, through MediaStore, or the folder the owner chose. */
class MusicFolder(private val context: Context) {
    private val resolver = context.contentResolver

    /** '', or why nothing can be saved now: 'folder' (deleted, or its card is out) or 'space'. */
    fun trouble(): String {
        val tree = Saving.tree(context) ?: return ""
        return when {
            !there(DocumentsContract.buildDocumentUriUsingTree(tree, DocumentsContract.getTreeDocumentId(tree))) -> "folder"
            (Saving.free(context) ?: Long.MAX_VALUE) < ROOM -> "space"
            else -> ""
        }
    }

    fun publish(path: String, folder: String, name: String): String = Saving.tree(context)
        ?.let { publishIn(it, File(path), folder.removePrefix(Saving.DEFAULT).trim('/'), name) } ?: publishInMusic(path, folder, name)

    /** A folder as the owner knows it: the chosen one instead of the usual one. */
    fun shown(folder: String) = Saving.label(context) + folder.removePrefix(Saving.DEFAULT)

    private fun there(document: Uri): Boolean = try {
        resolver.query(document, arrayOf(DocumentsContract.Document.COLUMN_DOCUMENT_ID), null, null, null)?.use { it.count > 0 } ?: false
    } catch (e: Exception) {
        false
    }

    /** In the phone's own storage the id of a document is its path. */
    private fun child(parent: Uri, name: String): Uri {
        val id = DocumentsContract.getDocumentId(parent)
        return DocumentsContract.buildDocumentUriUsingTree(parent, if (id.endsWith(':')) id + name else "$id/$name")
    }

    /** Copied under another name until it is complete, so no player sees half a song. */
    private fun publishIn(tree: Uri, file: File, folder: String, name: String): String {
        val refused = both("Android no dejó crear el archivo", "Android did not allow creating the file")
        var parent = DocumentsContract.buildDocumentUriUsingTree(tree, DocumentsContract.getTreeDocumentId(tree))
        for (part in folder.split('/').filter { it.isNotEmpty() }) {
            val next = child(parent, part)
            parent = if (there(next)) next
                else checkNotNull(DocumentsContract.createDocument(resolver, parent, DocumentsContract.Document.MIME_TYPE_DIR, part)) { refused }
        }
        child(parent, "$name.part").let { if (there(it)) DocumentsContract.deleteDocument(resolver, it) }  // the app died while copying
        val partial = checkNotNull(DocumentsContract.createDocument(resolver, parent, "application/octet-stream", "$name.part")) { refused }
        try {
            val copied = checkNotNull(resolver.openOutputStream(partial)) {
                both("Android no dejó escribir el archivo", "Android did not allow writing the file") }
                .use { to -> file.inputStream().use { it.copyTo(to) } }
            check(copied == file.length()) { both("La copia quedó incompleta", "The copy is incomplete") }
            val done = checkNotNull(DocumentsContract.renameDocument(resolver, partial, name)) { refused }
            tellPlayers(done)
            return done.toString()
        } catch (e: Exception) {
            try { DocumentsContract.deleteDocument(resolver, partial) } catch (gone: Exception) { }
            throw e
        }
    }

    private fun tellPlayers(document: Uri) =
        MediaScannerConnection.scanFile(context, arrayOf(Saving.file(DocumentsContract.getDocumentId(document)).path), null, null)

    /** The file stays invisible to players (IS_PENDING) until it is complete. */
    private fun publishInMusic(path: String, folder: String, name: String): String {
        val file = File(path)
        val values = ContentValues().apply {
            put(MediaStore.MediaColumns.DISPLAY_NAME, name)
            put(MediaStore.MediaColumns.MIME_TYPE, "audio/flac")
            put(MediaStore.MediaColumns.RELATIVE_PATH, folder)
            put(MediaStore.MediaColumns.IS_PENDING, 1)
        }
        val collection = MediaStore.Audio.Media.getContentUri(MediaStore.VOLUME_EXTERNAL_PRIMARY)
        val uri = checkNotNull(resolver.insert(collection, values)) {
            both("Android no dejó crear el archivo", "Android did not allow creating the file") }
        try {
            val copied = checkNotNull(resolver.openOutputStream(uri)) {
                both("Android no dejó escribir el archivo", "Android did not allow writing the file") }
                .use { to -> file.inputStream().use { it.copyTo(to) } }
            check(copied == file.length()) { both("La copia quedó incompleta", "The copy is incomplete") }
            values.clear()
            values.put(MediaStore.MediaColumns.IS_PENDING, 0)
            check(resolver.update(uri, values, null, null) == 1) {
                both("Android no publicó el archivo", "Android did not publish the file") }
        } catch (e: Exception) {
            resolver.delete(uri, null, null)
            throw e
        }
        return uri.toString()
    }

    /** False when the owner deleted it. A query leaves out unfinished files and the bin. */
    fun exists(uri: String): Boolean = try {
        val parsed = Uri.parse(uri)
        val listed = resolver.query(parsed, arrayOf(MediaStore.MediaColumns._ID), null, null, null)
            ?.use { it.count > 0 } ?: false
        listed && resolver.openFileDescriptor(parsed, "r")?.use { it.statSize > 0 } ?: false
    } catch (e: Exception) {
        false
    }

    /** The album in the file's tag, or '' when Android does not know the file. */
    fun album(uri: String): String = try {
        resolver.query(Uri.parse(uri), arrayOf(MediaStore.Audio.AudioColumns.ALBUM), null, null, null)
            ?.use { if (it.moveToFirst()) it.getString(0) else null }.orEmpty()
    } catch (e: Exception) {
        ""
    }

    /** Android may refuse if the app was reinstalled since: the old copy just stays. */
    fun delete(uri: String) {
        try {
            val file = Uri.parse(uri)
            if (inChosenFolder(file)) {
                DocumentsContract.deleteDocument(resolver, file)
                tellPlayers(file)
            } else resolver.delete(file, null, null)
        } catch (e: Exception) {
        }
    }

    private fun inChosenFolder(file: Uri) = file.authority != MediaStore.AUTHORITY

    /** Only cosmetic: the song is already safe under its first name. The address, which may change, is returned. */
    fun rename(uri: String, name: String): String {
        try {
            val file = Uri.parse(uri)
            if (inChosenFolder(file)) {
                if (DocumentsContract.getDocumentId(file).substringAfterLast('/') == name) return uri
                val renamed = DocumentsContract.renameDocument(resolver, file, name) ?: return uri
                tellPlayers(file)
                tellPlayers(renamed)
                return renamed.toString()
            }
            val values = ContentValues().apply { put(MediaStore.MediaColumns.DISPLAY_NAME, name) }
            resolver.update(file, values, null, null)
        } catch (e: Exception) {
        }
        return uri
    }
}

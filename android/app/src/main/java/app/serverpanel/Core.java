package app.serverpanel;

import android.content.Context;
import android.content.SharedPreferences;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import android.util.Base64;
import android.util.Log;
import java.security.GeneralSecurityException;
import java.security.KeyStore;
import java.security.SecureRandom;
import java.util.Arrays;
import javax.crypto.Cipher;
import javax.crypto.KeyGenerator;
import javax.crypto.SecretKey;
import javax.crypto.spec.GCMParameterSpec;

/** The part written in Go: SSH, files, updates and the local web interface. See os_android.go. */
class Core {
    static { System.loadLibrary("core"); }

    private static native String start(String files, String cache, byte[] key);

    /** Starts it once and returns the address of the interface, or "" if that failed. */
    static synchronized String start(Context c) {
        return start(c.getFilesDir().getPath(), c.getCacheDir().getPath(), key(c));
    }

    /** The key for the saved password. It is stored encrypted by a key that never leaves the phone's Keystore. */
    private static byte[] key(Context c) {
        SharedPreferences p = c.getSharedPreferences("core", Context.MODE_PRIVATE);
        try {
            KeyStore ks = KeyStore.getInstance("AndroidKeyStore");
            ks.load(null);
            SecretKey lock = (SecretKey) ks.getKey("vault", null);
            String saved = p.getString("key", null);
            if (lock != null && saved != null) {
                try {
                    byte[] b = Base64.decode(saved, 0);
                    Cipher x = Cipher.getInstance("AES/GCM/NoPadding");
                    x.init(Cipher.DECRYPT_MODE, lock, new GCMParameterSpec(128, b, 0, 12));
                    return x.doFinal(b, 12, b.length - 12);
                } catch (GeneralSecurityException | IllegalArgumentException e) {
                    Log.w("ServerPanel", "The saved password can't be read any more", e);
                }
            }
            if (lock == null) {
                KeyGenerator g = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore");
                g.init(new KeyGenParameterSpec.Builder("vault", KeyProperties.PURPOSE_ENCRYPT | KeyProperties.PURPOSE_DECRYPT)
                        .setBlockModes(KeyProperties.BLOCK_MODE_GCM).setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE).build());
                lock = g.generateKey();
            }
            byte[] key = new byte[32];
            new SecureRandom().nextBytes(key);
            Cipher x = Cipher.getInstance("AES/GCM/NoPadding");
            x.init(Cipher.ENCRYPT_MODE, lock);
            byte[] iv = x.getIV(), in = x.doFinal(key), out = Arrays.copyOf(iv, iv.length + in.length);
            System.arraycopy(in, 0, out, iv.length, in.length);
            p.edit().putString("key", Base64.encodeToString(out, Base64.NO_WRAP)).commit();
            return key;
        } catch (Exception e) {
            Log.e("ServerPanel", "No Keystore, so the password can't be remembered", e);
            return new byte[0];
        }
    }
}

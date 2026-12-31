package app.serverpanel;

import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.security.GeneralSecurityException;
import java.security.MessageDigest;
import java.util.Arrays;
import java.util.Base64;
import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;

/** Opens what seal() in remote/agent.py closed: base64(nonce, data xor HMAC keystream, HMAC of both). */
class Seal {
    static String open(String key, String text) throws GeneralSecurityException {
        byte[] k = Base64.getDecoder().decode(key), raw = Base64.getDecoder().decode(text);
        if (raw.length < 48) throw new GeneralSecurityException("Too short");
        byte[] body = Arrays.copyOf(raw, raw.length - 32), tag = Arrays.copyOfRange(raw, raw.length - 32, raw.length);
        if (!MessageDigest.isEqual(mac(mac(k, "authenticate".getBytes(StandardCharsets.UTF_8)), body), tag))
            throw new GeneralSecurityException("Not from the laptop");
        byte[] enc = mac(k, "encrypt".getBytes(StandardCharsets.UTF_8)), out = new byte[body.length - 16], pad = null;
        ByteBuffer block = ByteBuffer.allocate(20).put(body, 0, 16);
        for (int i = 0; i < out.length; i++) {
            if (i % 32 == 0) pad = mac(enc, block.putInt(16, i / 32).array());
            out[i] = (byte) (body[16 + i] ^ pad[i % 32]);
        }
        return new String(out, StandardCharsets.UTF_8);
    }

    private static byte[] mac(byte[] key, byte[] data) throws GeneralSecurityException {
        Mac m = Mac.getInstance("HmacSHA256");
        m.init(new SecretKeySpec(key, "HmacSHA256"));
        return m.doFinal(data);
    }
}

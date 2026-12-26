// Writes the colour of each potion for items.txt. See build.sh.
import java.util.TreeSet;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.world.item.alchemy.PotionContents;

public class Dump {
    public static void main(String[] a) {
        net.minecraft.SharedConstants.tryDetectVersion();
        net.minecraft.server.Bootstrap.bootStrap();
        var out = new TreeSet<String>();
        for (var p : BuiltInRegistries.POTION)
            out.add("potion %s %06x".formatted(BuiltInRegistries.POTION.getKey(p).getPath(),
                PotionContents.getColorOptional(p.getEffects()).orElse(0x385dc6) & 0xffffff));
        out.forEach(System.err::println);
    }
}

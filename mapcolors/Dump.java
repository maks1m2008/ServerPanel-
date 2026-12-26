// Writes colors.txt: the colour Minecraft's own maps use for every block. See build.sh.
import java.util.*;
import net.minecraft.core.BlockPos;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.world.level.EmptyBlockGetter;

public class Dump {
    public static void main(String[] a) {
        net.minecraft.SharedConstants.tryDetectVersion();
        net.minecraft.server.Bootstrap.bootStrap();
        var byColor = new TreeMap<Integer, TreeSet<String>>();
        for (var b : BuiltInRegistries.BLOCK) {
            int c = b.defaultBlockState().getMapColor(EmptyBlockGetter.INSTANCE, BlockPos.ZERO).col;
            byColor.computeIfAbsent(c, k -> new TreeSet<>()).add(BuiltInRegistries.BLOCK.getKey(b).getPath());
        }
        // 000000 is Minecraft's "not drawn on maps": air, glass, torches
        byColor.forEach((c, names) -> System.err.println("%06x %s".formatted(c, String.join(" ", names))));
    }
}

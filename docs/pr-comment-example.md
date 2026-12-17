<!-- Generated from the featured public recording; the head SHA below is a placeholder. -->
## 🏁 Photo Finish

Automated repair verified a fix.

seconds: 6.12; estimated USD: 0.0781

## Benchmark

| Mode | Seconds | Modeled USD |
| --- | --- | --- |
| Race | 6.12 | 0.0781 |
| Auto | 80.43 | 0.0765 |

13.15× faster than Auto alone

Tests passed: 441
Model: deepseek-v4p1-flash-1017-ultrafast

Head commit: 0000000000000000000000000000000000000000

<details><summary>Verified patch</summary>

Hunk line numbers are relative to the displayed search blocks.
```diff
--- a/boltons/setutils.py
+++ b/boltons/setutils.py
@@ -1,4 +1,6 @@
     def _get_real_index(self, index):
         if index < 0:
             index += len(self)
+            if index < 0:
+                raise IndexError('IndexedSet index out of range')
         if not self.dead_indices:
--- a/boltons/setutils.py
+++ b/boltons/setutils.py
@@ -1,6 +1,4 @@
         else:
             iter_slice = self.iter_slice(start, stop, step)
             return self.from_iterable(iter_slice)
-        if index < 0:
-            index += len(self)
         real_index = self._get_real_index(index)
--- a/boltons/setutils.py
+++ b/boltons/setutils.py
@@ -2,4 +2,12 @@
         "pop(index) -> remove the item at a given index (-1 by default)"
         item_index_map = self.item_index_map
         len_self = len(item_index_map)
-        if index is None or index == -1 or index == len_self - 1:
+        if index is None:
+            if not len_self:
+                raise IndexError('pop from empty IndexedSet')
+            index = -1
+        if index < 0:
+            index += len_self
+        if not 0 <= index < len_self:
+            raise IndexError('pop index out of range')
+        if index == len_self - 1:
```

</details>

![Finish camera from the recorded Boltons race](finish-camera.svg)

*Example rendered from a recorded public race. The head SHA is illustrative, and no comment was posted.*

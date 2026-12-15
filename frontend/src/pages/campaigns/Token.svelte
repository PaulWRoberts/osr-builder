<script>
  let { csrf } = $props();
</script>
<input type="hidden" name="csrf" value={csrf}>

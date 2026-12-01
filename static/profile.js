function profileAvatar(person) {
  const content = person.avatar_version
    ? `<img src="/api/profiles/${encodeURIComponent(person.uid)}/avatar?v=${encodeURIComponent(person.avatar_version)}" alt="">`
    : esc(Array.from(person.name)[0] || "U");
  return `<span class="avatar" aria-hidden="true">${content}</span>`;
}

async function copyUid(button) {
  try {
    await navigator.clipboard.writeText(state.user.uid);
    toast("UID 已复制");
  } catch {
    const field = button.closest(".uid-row").querySelector(".uid-field");
    field.focus();
    field.select();
    toast("已选中 UID，可手动复制");
  }
}

async function avatarThumbnail(file) {
  if (!["image/png", "image/jpeg", "image/webp"].includes(file.type) || file.size > 5 * 1024 * 1024)
    throw Error("请选择 5 MB 以内的 JPG、PNG 或 WebP 图片");
  const image = new Image();
  const url = URL.createObjectURL(file);
  try {
    image.src = url;
    await image.decode();
    const side = 96, crop = Math.min(image.naturalWidth, image.naturalHeight);
    const canvas = document.createElement("canvas");
    canvas.width = canvas.height = side;
    const ctx = canvas.getContext("2d");
    ctx.fillStyle = "#e6eef9";
    ctx.fillRect(0, 0, side, side);
    ctx.drawImage(image, (image.naturalWidth-crop)/2, (image.naturalHeight-crop)/2, crop, crop, 0, 0, side, side);
    const pixels = ctx.getImageData(0, 0, side, side).data;
    const rgb = [];
    for (let i = 0; i < pixels.length; i += 4) rgb.push(pixels[i], pixels[i+1], pixels[i+2]);
    return {rgb: btoa(String.fromCharCode(...rgb)), preview: canvas.toDataURL()};
  } finally {
    URL.revokeObjectURL(url);
  }
}

function accountMenu() {
  const person = state.user;
  let avatar, revision = 0;
  modal("我的账号", `<div class="profile-fields"><div class="profile-photo">${profileAvatar(person)}
    <input hidden type="file" id="profileFile" accept="image/png,image/jpeg,image/webp">
    <button type="button" class="btn light small" onclick="document.getElementById('profileFile').click()">选择头像</button>
    <button type="button" id="clearAvatar" class="link" ${person.avatar_version ? "" : "hidden"}>移除头像</button></div>
    ${field("昵称","name","昵称","text",person.name)}
    <div class="field"><label for="ownUid">UID</label><div class="uid-row"><input readonly id="ownUid" class="uid-field" value="${esc(person.uid)}"><button type="button" class="btn light small" onclick="copyUid(this)">复制</button></div></div>
    <div class="row-sub">${esc(person.email)}</div>
    <div class="controls account-actions"><button type="button" class="btn light" onclick="this.closest('.modal-wrap').remove();logout()">退出登录</button><button type="button" class="btn danger" onclick="this.closest('.modal-wrap').remove();logoutAll()">退出所有设备</button></div></div>`,
    async form => {
      const result = await api("/api/me/profile", {method:"PATCH", body:{name:form.get("name"), avatar_rgb:avatar}});
      Object.assign(person, result);
      const account = $(".account-button");
      if (account) account.innerHTML = profileAvatar(person) + `<span class="account-name">${esc(person.name)}</span>`;
      if (mobileClient && $("#mobileProfile")) $("#mobileProfile").innerHTML = mobileIdentity();
      toast("账号资料已保存");
    }, "保存");
  const file = $("#profileFile"), preview = $(".profile-photo .avatar"), clear = $("#clearAvatar");
  const save = file.closest("form").querySelector('[type="submit"]');
  $("#field-name").maxLength = 80;
  clear.onclick = () => {
    revision++;
    avatar = "";
    preview.textContent = Array.from(person.name)[0];
    file.value = "";
    clear.hidden = true;
    save.disabled = false;
  };
  file.onchange = async () => {
    if (!file.files.length) return;
    const current = ++revision;
    save.disabled = true;
    try {
      const image = await avatarThumbnail(file.files[0]);
      if (current !== revision) return;
      avatar = image.rgb;
      preview.innerHTML = `<img src="${image.preview}" alt="">`;
      clear.hidden = false;
    } catch (e) {
      toast(e.message);
    } finally {
      if (current === revision) save.disabled = false;
    }
  };
}

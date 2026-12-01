const friendMessageLimit = 1000;

function friendUrl(uid) {
  return "/api/friends/" + encodeURIComponent(uid);
}

function addFriend() {
  modal("添加好友", field("对方的 UID","uid","粘贴 UID"), async form => {
    const peer = form.get("uid").trim();
    if (!/^\d{8}$/.test(peer)) throw Error("请输入 8 位数字 UID");
    await api(friendUrl(peer)+"/request", {method:"POST"});
    await friendsPage();
    toast("已发送好友申请");
  }, "发送申请");
  $("#field-uid").inputMode = "numeric";
  $("#field-uid").maxLength = 8;
}

async function changeFriend(peer, action) {
  if (action === "remove" && !confirm("解除好友关系将清除双方的聊天记录，并关闭彼此的好友分享。确定解除？")) return;
  try {
    await api(friendUrl(peer)+(action === "accept" ? "/accept" : "?pending="+String(action !== "remove")), {method:action === "accept" ? "POST" : "DELETE"});
    await friendsPage();
  } catch (e) { toast(e.message); }
}

function contactRows(list, group, selected) {
  return list.map(person => {
    const id = esc(person.uid);
    const identity = profileAvatar(person) + `<span class="contact-name">${esc(person.name)}${group === "friends" ? "" : `<small title="${id}">UID · ${esc(person.uid)}</small>`}</span>`;
    if (group === "friends") return `<button class="contact-select" data-uid="${id}" aria-pressed="${selected === person.uid}" onclick="selectFriend(this.dataset.uid)">${identity}</button>`;
    const controls = group === "incoming"
      ? '<button type="button" class="btn light small" data-action="accept">接受</button><button type="button" class="link" data-action="decline">拒绝</button>'
      : '<button type="button" class="link" data-action="cancel">撤回</button>';
    return `<div class="contact-request" data-uid="${id}"><div class="contact-identity">${identity}</div><div class="controls">${controls}</div></div>`;
  }).join("");
}

function selectFriend(uid) {
  state.friendUid = uid;
  history.replaceState(null,"","?friend="+encodeURIComponent(uid));
  friendsPage().catch(e=>toast(e.message));
}

function messageMarkup(message) {
  const mine = message.sender === state.user.id;
  const content = message.kind === "text" ? `<p>${esc(message.body)}</p>` :
    `<button class="shared-message" onclick="openFriendShare(${message.id})">${icon(message.kind === "meeting" ? "file" : "headphones",18)}
      <span><small>${message.kind === "meeting" ? "会议" : "录音"}</small><strong>${esc(message.body)}</strong></span>${icon("chevron",14)}</button>`;
  const stamp = new Date(message.created).toLocaleString("zh-CN",{month:"numeric",day:"numeric",hour:"2-digit",minute:"2-digit"});
  return `<article class="direct-message ${mine?"mine":""}" data-id="${message.id}">${content}<time>${stamp}</time></article>`;
}

async function friendsPage() {
  if (state.page !== "friends") return;
  const content = $("#content");
  content.innerHTML = head("","好友","",button("添加好友","addFriend()")) + `
    <div class="friends-layout" id="friendsPage"><aside class="card contacts-panel">
      <div class="uid-label"><label for="friendsUid">我的 UID</label><div class="uid-row"><input id="friendsUid" class="uid-field" readonly value="${esc(state.user.uid)}"><button class="btn light small" onclick="copyUid(this)">复制</button></div></div>
      <div id="contactList"></div></aside><section class="card conversation" aria-label="好友对话"></section></div>`;
  const root = $("#friendsPage"), list = root.querySelector("#contactList"), chat = root.querySelector(".conversation");
  let contactSnapshot, currentPeer, chatVersion = 0, first = 0, last = 0, nextLoad;
  list.onclick = e => {
    const button = e.target.closest("[data-action]");
    if (button) changeFriend(button.closest("[data-uid]").dataset.uid, button.dataset.action);
  };

  function renderChat(person) {
    chatVersion++;
    first = last = 0;
    nextLoad = null;
    if (!person) {
      chat.innerHTML = empty("添加好友后即可发送消息。");
      return;
    }
    chat.innerHTML = `<header class="conversation-head">${mobileClient ? '<button class="link" aria-label="返回好友列表" onclick="mobileContacts()">‹ 好友</button>' : ""}<strong>${esc(person.name)}</strong><button class="link" data-remove>解除好友</button></header>
      <button class="link earlier" hidden>更早的消息</button><div class="message-log" aria-label="聊天记录"></div>
      <form class="message-compose"><label for="friendText">文字消息</label><textarea id="friendText" rows="3" placeholder="输入消息"></textarea>
      <div class="compose-actions"><button type="button" class="btn light small" data-share>分享录音或会议</button><span class="text-count"></span><button class="btn small" type="submit">发送</button></div></form>`;
    const form = chat.querySelector("form"), input = form.querySelector("textarea"), send = form.querySelector('[type="submit"]');
    const peer = person.uid;
    let key, sending = false;
    function count() {
      const size = Array.from(input.value).length;
      form.querySelector(".text-count").textContent = size+" / "+friendMessageLimit;
      send.disabled = sending || !input.value.trim() || size > friendMessageLimit;
    }
    count();
    input.oninput = () => { key = null; count(); };
    input.onpaste = input.ondrop = e => {
      if ((e.clipboardData || e.dataTransfer)?.files.length) {
        e.preventDefault(); toast("聊天仅支持纯文本和站内分享");
      }
    };
    chat.querySelector("[data-remove]").onclick = () => changeFriend(peer,"remove");
    chat.querySelector("[data-share]").onclick = () => shareFromChat(peer).catch(e=>toast(e.message));
    chat.querySelector(".earlier").onclick = async e => {
      const older = e.currentTarget, log = chat.querySelector(".message-log");
      older.disabled = true;
      try {
        const batch = await api(friendUrl(peer)+"/messages?before="+first);
        if (!log.isConnected) return;
        const height = log.scrollHeight;
        log.insertAdjacentHTML("afterbegin",batch.map(messageMarkup).join(""));
        if (batch.length) first = batch[0].id;
        log.scrollTop += log.scrollHeight-height;
        older.hidden = batch.length < 50;
      } catch (error) { toast(error.message); }
      finally { older.disabled = false; }
    };
    form.onsubmit = async e => {
      e.preventDefault();
      if (send.disabled) return;
      sending = true; count();
      const text = input.value;
      key ||= crypto.randomUUID();
      try {
        await api(friendUrl(peer)+"/messages",{method:"POST",body:{kind:"text",text,request_key:key}});
        if (input.value === text) { input.value = ""; key = null; }
        await loadMessages();
      } catch (error) { toast(error.message); }
      finally { sending = false; count(); }
    };
  }

  async function fetchMessages(peer, version) {
    const batch = await api(friendUrl(peer)+"/messages"+(last ? "?after="+last : ""));
    if (!root.isConnected || version !== chatVersion) return;
    const log = chat.querySelector(".message-log");
    if (!first) {
      chat.querySelector(".earlier").hidden = batch.length < 50;
      if (!batch.length) { log.innerHTML = empty("暂无消息"); return; }
    }
    if (!batch.length) return;
    const atEnd = !last || log.scrollTop + log.clientHeight >= log.scrollHeight - 24;
    log.querySelector(".empty")?.remove();
    log.insertAdjacentHTML("beforeend",batch.map(messageMarkup).join(""));
    first ||= batch[0].id;
    last = batch[batch.length-1].id;
    if (atEnd || batch[batch.length-1].sender === state.user.id) log.scrollTop = log.scrollHeight;
  }
  function loadMessages() {
    if (!currentPeer) return;
    if (nextLoad) return nextLoad;
    const version = chatVersion;
    nextLoad = fetchMessages(currentPeer,version).finally(()=>{ if (version === chatVersion) nextLoad = null; });
    return nextLoad;
  }
  async function refresh() {
    const previous = /^\d{8}$/.test(state.friendUid) ? "?previous_uid=" + state.friendUid : "";
    const data = await api("/api/friends" + previous);
    if (!root.isConnected) return;
    const person = data.friends.find(p=>p.uid === state.friendUid || p.id === state.friendUid || p.uid === data.selected_uid) || (mobileClient ? null : data.friends[0]);
    const selected = person?.uid || null;
    if (selected && selected === data.selected_uid && selected !== state.friendUid) history.replaceState(null, "", "?friend=" + selected);
    state.friendUid = selected;
    if (mobileClient) {
      root.classList.toggle("in-conversation", Boolean(selected));
      content.querySelector(".pagehead").hidden = Boolean(selected);
    }
    const snapshot = JSON.stringify([data,selected]);
    if (contactSnapshot !== snapshot) {
      list.innerHTML = [["incoming","收到的申请"],["outgoing","已发出的申请"],["friends","好友列表"]].map(([group,title]) =>
        data[group].length || group === "friends" ? `<section><h3>${title}</h3>${contactRows(data[group],group,selected) || '<p class="row-sub">暂无好友</p>'}</section>` : "").join("");
      contactSnapshot = snapshot;
      if (currentPeer !== selected) {currentPeer = selected; renderChat(person);}
      else if (person) chat.querySelector(".conversation-head strong").textContent = person.name;
    }
    await loadMessages();
  }
  async function poll() {
    if (!root.isConnected) return;
    try { if (!document.hidden) await refresh(); }
    catch (e) { if (root.isConnected) toast(e.message); }
    if (root.isConnected) setTimeout(poll,4000);
  }
  await refresh();
  if (root.isConnected) setTimeout(poll,4000);
}

async function sendFriendResource(peer, kind, resource_id, request_key) {
  await api(friendUrl(peer)+"/messages",{method:"POST",body:{kind,resource_id,request_key}});
  toast("已分享给好友");
}

async function shareToFriend(kind, id) {
  try {
    const {friends} = await api("/api/friends");
    if (!friends.length) return toast("请先在「好友」中添加好友");
    const key = crypto.randomUUID();
    modal("分享给好友", `<div class="field"><label for="sharePeer">选择好友</label><select id="sharePeer" name="peer">${friends.map(p=>`<option value="${esc(p.uid)}">${esc(p.name)} · ${esc(p.uid)}</option>`).join("")}</select></div>`,
      form=>sendFriendResource(form.get("peer"),kind,id,key),"发送分享");
  } catch (e) { toast(e.message); }
}

async function shareFromChat(peer) {
  const meetings = await api("/api/meetings");
  if (!meetings.length) return toast("暂无可分享的会议或录音");
  const key = crypto.randomUUID();
  modal("分享录音或会议", `<div class="field"><label for="shareMeetingList">会议</label><select id="shareMeetingList" name="meeting">${meetingOptions(meetings)}</select></div>
    <div class="field"><label for="shareResource">分享内容</label><select id="shareResource" name="recording"></select></div>`,
    async form=>{
      const rid=form.get("recording");
      await sendFriendResource(peer,rid ? "recording" : "meeting",rid || form.get("meeting"),key);
      await friendsPage();
    },"发送分享");
  const select = $("#shareMeetingList"), items = $("#shareResource"), submit = select.closest("form").querySelector('[type="submit"]');
  async function recordings() {
    const mid = select.value;
    submit.disabled = true; items.replaceChildren();
    try {
      const meeting = await api("/api/meetings/"+encodeURIComponent(mid));
      if (select.value !== mid) return;
      items.add(new Option("整个会议",""));
      for (const r of meeting.recordings) items.add(new Option(r.title || r.id.slice(0,8),r.id));
      submit.disabled = false;
    } catch (e) { toast(e.message); }
  }
  select.onchange = recordings;
  await recordings();
}

function openFriendShare(id) {
  state.shared = {id, direct:true};
  state.sharedRecording = null; state.sharedTab = "summary";
  state.page = "friendShare";
  history.replaceState(null,"","?friend="+encodeURIComponent(state.friendUid)+"&message="+id);
  return render();
}

function backToFriends() {
  state.shared = null;
  state.page = "friends";
  history.replaceState(null,"","?friend="+encodeURIComponent(state.friendUid));
  return render();
}

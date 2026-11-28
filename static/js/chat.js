const $ = id => document.getElementById(id);
const state = {
	me: null,
	kind: null,
	name: null,
	last: 0,
	count: 0,
	unread: { direct: {}, channel: {} },
	peers: {},
	linked: {},
	busy: false,
};
const POLL_MS = 3000;

async function api(path, options) {
	const response = await fetch(path, options);
	if (response.status === 401) {
		location.href = '/login.html';
		throw new Error('Session expired');
	}
	const body = await response.json().catch(() => ({}));
	if (!response.ok) throw new Error(body.error || response.statusText);
	return body;
}

function post(path, payload) {
	return api(path, {
		method: 'POST',
		headers: { 'Content-Type': 'application/json' },
		body: JSON.stringify(payload),
	});
}

function tell(text) {
	$('status').textContent = text;
	setTimeout(() => { $('status').textContent = ''; }, 4000);
}

function fail(error) {
	tell(error.message);
}

function fill(list, items, build) {
	list.replaceChildren(...items.map(build));
}

function userItem(user) {
	const li = document.createElement('li');
	const dot = document.createElement('span');
	dot.className = 'dot';
	const name = document.createElement('span');
	name.textContent = user.username + (user.username === state.me ? ' (you)' : '');
	const ip = document.createElement('small');
	ip.textContent = user.ip + ':' + user.port;
	li.append(dot, name, ip);
	if (user.username !== state.me) {
		const open = state.kind === 'direct' && state.name === user.username;
		if (open) li.className = 'open';
		addBadge(li, 'direct', user.username);
		li.onclick = () => openChat('direct', user.username);
	}
	return li;
}

function addBadge(li, kind, name) {
	const unread = state.unread[kind][name];
	const open = state.kind === kind && state.name === name;
	if (!unread || open) return;
	const badge = document.createElement('span');
	badge.className = 'badge';
	badge.textContent = unread;
	li.append(badge);
}

function channelItem(channel) {
	const li = document.createElement('li');
	li.textContent = '# ' + channel.channel;
	if (state.kind === 'channel' && state.name === channel.channel) li.className = 'open';
	addBadge(li, 'channel', channel.channel);
	li.onclick = () => openChat('channel', channel.channel);
	return li;
}

function messageItem(message) {
	const div = document.createElement('div');
	div.className = 'msg' + (message.incoming ? '' : ' mine');
	const sender = document.createElement('b');
	sender.textContent = message.from;
	const time = document.createElement('time');
	time.textContent = new Date(message.at * 1000).toLocaleTimeString();
	const text = document.createElement('p');
	text.textContent = message.text;
	div.append(sender, time, text);
	if (message.file && message.incoming) {
		const link = document.createElement('a');
		link.href = '/download-file?from=' + encodeURIComponent(message.from) + '&name=' + encodeURIComponent(message.file);
		link.textContent = 'Download ' + message.file;
		div.append(link);
	}
	return div;
}

function showMessages(all) {
	const box = $('messages');
	const first = state.last === 0;
	const messages = all.filter(message => message.id > state.last);
	const atBottom = box.scrollHeight - box.scrollTop - box.clientHeight < 40;
	if (first) box.replaceChildren();
	messages.forEach(message => box.append(messageItem(message)));
	if (messages.length) state.last = messages[messages.length - 1].id;
	if (!box.children.length) {
		const empty = document.createElement('div');
		empty.className = 'empty';
		empty.textContent = 'No messages yet';
		box.append(empty);
	}
	if (first || atBottom) box.scrollTop = box.scrollHeight;
}

async function poll() {
	if (!state.name) return;
	if ($('relay').checked) return pollServer();
	const key = state.kind === 'channel' ? 'channel=' : 'peer=';
	const query = 'kind=' + state.kind + '&' + key + encodeURIComponent(state.name) + '&after=' + state.last;
	const body = await api('/peer-messages?' + query);
	if (body.messages.length || state.last === 0) showMessages(body.messages);
}

async function pollServer() {
	const key = state.kind === 'channel' ? 'channel=' : 'to=';
	const body = await api('/get-messages?' + key + encodeURIComponent(state.name) + '&after=' + state.last);
	const messages = body.messages.map(message => ({ id: message.id, from: message.sender, text: message.text, at: message.sent_at, incoming: message.sender !== state.me }));
	if (messages.length || state.last === 0) showMessages(messages);
}

async function link(peers) {
	const fresh = peers.filter(peer => {
		const key = peer.username + '@' + peer.ip + ':' + peer.port;
		return peer.username !== state.me && !state.linked[key];
	});
	await Promise.all(fresh.map(async peer => {
		const key = peer.username + '@' + peer.ip + ':' + peer.port;
		try {
			await post('/connect-peer', { ip: peer.ip, port: peer.port, username: peer.username });
			state.linked[key] = true;
		} catch (error) {
			fail(error);
		}
	}));
}

async function fileStatus() {
	const body = await api('/file-status');
	const latest = body.transfers[body.transfers.length - 1];
	state.busy = body.transfers.some(item => item.state === 'sending');
	if (!latest) return;
	const percent = latest.total ? Math.round(100 * latest.done / latest.total) : 100;
	$('bar').style.width = (latest.state === 'done' ? 100 : percent) + '%';
	const reason = latest.reason ? ' (' + latest.reason + ')' : '';
	$('fstatus').textContent = latest.name + ' to ' + latest.peer + ': ' + latest.state + reason + ', ' + latest.done + '/' + latest.total + ' chunks';
}

async function refresh() {
	const [list, channels, notes] = await Promise.all([
		api('/get-list'), api('/channels'), api('/peer-notifications'),
	]);
	state.unread = notes.unread;
	state.peers = {};
	list.peers.forEach(peer => { state.peers[peer.username] = peer; });
	await link(list.peers);
	fill($('users'), list.peers, userItem);
	fill($('channels'), channels.channels, channelItem);
	await fileStatus();
}

async function openChat(kind, name) {
	state.kind = kind;
	state.name = name;
	state.last = 0;
	$('title').textContent = (kind === 'channel' ? '# ' : '@ ') + name;
	$('text').disabled = false;
	$('send').disabled = false;
	$('attach').disabled = false;
	$('messages').replaceChildren();
	await poll();
	await refresh();
	$('text').focus();
}

async function tick() {
	try {
		state.count += 1;
		if (state.count % 3 === 1) await refresh();
		else if (state.busy) await fileStatus();
		await poll();
	} catch (error) {
		fail(error);
	}
	setTimeout(tick, POLL_MS);
}

$('join').onsubmit = async event => {
	event.preventDefault();
	const name = $('channel-name').value.trim();
	try {
		await post('/join-channel', { channel: name });
		$('channel-name').value = '';
		await openChat('channel', name);
	} catch (error) {
		fail(error);
	}
};

$('compose').onsubmit = async event => {
	event.preventDefault();
	const text = $('text').value.trim();
	if (!text || !state.name) return;
	try {
		if ($('relay').checked) {
			const target = state.kind === 'channel' ? { channel: state.name } : { to: state.name };
			await post('/send-message', { ...target, text });
			tell('Sent through the server');
		} else if (state.kind === 'channel') {
			const body = await api('/channel-members?channel=' + encodeURIComponent(state.name));
			const result = await post('/send-channel', { channel: state.name, text, members: body.members });
			tell('Sent to ' + result.sent + ' of ' + result.total + ' peers');
		} else {
			const peer = state.peers[state.name];
			if (!peer) throw new Error(state.name + ' is not online');
			await post('/send-peer', { ip: peer.ip, port: peer.port, text });
			tell('Sent to ' + state.name);
		}
		$('text').value = '';
		await poll();
	} catch (error) {
		fail(error);
	}
};

async function shareFile(file) {
	if (!file || !state.name) return tell('Open a chat first');
	try {
		const data = await new Promise((done, reject) => {
			const reader = new FileReader();
			reader.onload = () => done(reader.result.split(',')[1]);
			reader.onerror = reject;
			reader.readAsDataURL(file);
		});
		const { name } = await post('/upload-file', { name: file.name, data });
		let targets = [state.peers[state.name]];
		if (state.kind === 'channel') {
			const body = await api('/channel-members?channel=' + encodeURIComponent(state.name));
			targets = body.members.filter(member => member.username !== state.me);
		}
		if (!targets[0]) throw new Error(state.name + ' is not online');
		const channel = state.kind === 'channel' ? state.name : undefined;
		await Promise.all(targets.map((peer, index) => post('/send-file', { ip: peer.ip, port: peer.port, name, channel, own: index === 0 })));
		state.busy = true;
		tell('Sending ' + name + ' to ' + targets.length + ' peer(s)');
	} catch (error) {
		fail(error);
	}
}

$('relay').onchange = () => {
	if (state.name) openChat(state.kind, state.name).catch(fail);
};

$('attach').onclick = () => $('file').click();
$('file').onchange = () => {
	shareFile($('file').files[0]);
	$('file').value = '';
};
document.querySelector('.chat').ondragover = event => event.preventDefault();
document.querySelector('.chat').ondrop = event => {
	event.preventDefault();
	shareFile(event.dataTransfer.files[0]);
};

$('logout').onclick = async () => {
	await fetch('/logout', { method: 'POST' });
	location.href = '/login.html';
};

(async () => {
	const me = await (await fetch('/me')).json();
	if (!me.username) {
		location.href = '/login.html';
		return;
	}
	state.me = me.username;
	$('me').textContent = me.username;
	$('status').textContent = 'Starting your peer';
	const peer = await post('/start-peer', {});
	const info = { port: peer.port };
	await post('/submit-info', info);
	await post('/add-list', {});
	$('port').textContent = 'Port ' + peer.port;
	$('status').textContent = '';
	tick();
})();

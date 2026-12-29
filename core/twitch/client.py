"""Talking to Twitch: sign-in with a device code, and the API calls the points miner makes.

Twitch has no public API for channel points, so this uses the same endpoints as its own web and TV apps
(the way Twitch Channel Points Miner does). Only the standard library is used.
"""
from __future__ import annotations

import base64
import gzip
import ipaddress
import json
import re
import secrets
import socket
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib

CLIENT_ID_TV = "ue6666qo983tsx6so1t0vnawi233wa"  # device-code sign-in and API calls
CLIENT_ID_WEB = "kimne78kx3ncx6brgo4mv6wki5h1ko"  # the Hermes websocket
CLIENT_VERSION = "ef928475-9403-42f2-8a34-55784bd08e16"
GQL_URL = "https://gql.twitch.tv/gql"
CHAT_SCOPE = "chat:edit"  # replying to a mention; sign-ins from before 3.2.0 don't have it
SCOPES = f"channel_read {CHAT_SCOPE} chat:read user_blocks_edit user_blocks_read user_follows_edit user_read"
UA_TV = ("Mozilla/5.0 (Linux; Android 7.1; Smart Box C1) AppleWebKit/537.36 (KHTML, like Gecko) "
         "Chrome/108.0.0.0 Safari/537.36")
UA_WEB = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
          "Chrome/131.0.0.0 Safari/537.36")

# persisted queries: operation name -> sha256 of the query Twitch's own apps send
OPS = {
    "ChannelFollows": "eecf815273d3d949e5cf0085cc5084cd8a1b5b7b6f7990cf43cb0beadf546907",
    "FollowButton_FollowUser": "800e7346bdf7e5278a3c1d3f21b2b56e2639928f86815677a7126b093b2fdd08",
    "FollowButton_UnfollowUser": "f7dae976ebf41c755ae2d758546bfd176b4eeb856656098bb40e0a672ca0d880",
    "ChannelPointsContext": "7fe050e3761eb2cf258d70ee1a21cbd76fa8cf3d7e7b12fc437e7029d446b5e3",
    "ClaimCommunityPoints": "46aaeebe02c99afdf4fc97c7c0cba964124bf6b0af229395f1f6d1feed05b3d0",
    "CommunityMomentCallout_Claim": "e2d67415aead910f7f9ceb45a77b750a1e1d9622c936d832328a0689e054db62",
    "JoinRaid": "c6a332a86d1087fbbb1a8623aa01bd1313d2386e7c63be60fdb2d1901f01a4ae",
    "PlaybackAccessToken": "ed230aa1e33e07eebb8928504583da78a5173989fadfb1ac94be06a04f3cdbe9",
    "VideoPlayerStreamInfoOverlayChannel": "e785b65ff71ad7b363b34878335f27dd9372869ad0c5740a130b9268bcdbe7e7",
    "WithIsStreamLiveQuery": "04e46329a6786ff3a81c01c50bfa5d725902507a0deb83b0edbf7abe7a3716ea",
    "SubscriptionsManagement_SubscriptionBenefits": "dfac9fc0965996a636f07fd98ae5f9878a628134b330b47a0d26c02a0c225854",
    "MakePrediction": "b44682ecc88358817009f20e69d75081b1e58825bb40aa53d5dbadcc17c881d8",
    "ViewerDropsDashboard": "d9cae7761dafab85908c85e6683cb4201b449e66ac3bb5e894f15ff12aeafaa7",
    "DropCampaignDetails": "039277bf98f3130929262cc7c6efd9c141ca3749cb6dca442fc8ead9a53f77c1",
    "UserPointsContribution": "23ff2c2d60708379131178742327ead913b93b1bd6f665517a6d9085b73f661f",
    "ContributeCommunityPointsCommunityGoal": "5774f0ea5d89587d73021a2e03c3c44777d903840c608754a1be519f51e37bb6",
    "Inventory": "3ab317a5753b25125f47d4ce962ebe928ff4e85047b77508340c94ebc20b6230",
    "DropsPage_ClaimDropRewards": "3b8a08f5a35dc95d7de229dea731a106a9aa9fa2e84c8f693fd159943f273e4f",
}


def _web_link(value):
    """The address, or "" when it isn't a web page."""
    text = str(value or "").strip()
    return text if text.lower().startswith(("https://", "http://")) else ""


def _iso(value):
    return str(value or "")


def _benefits(drop):
    out = []
    for edge in drop.get("benefitEdges") or []:
        benefit = edge.get("benefit") or {}
        if benefit.get("name"):
            out.append({"id": str(benefit.get("id") or ""), "name": benefit["name"], "image": benefit.get("imageAssetURL") or ""})
    return out


def parse_campaign(raw):
    """Twitch's DropCampaignDetails campaign as a plain dict."""
    game = raw.get("game") or {}
    allow = raw.get("allow") or {}
    channels = allow.get("channels")
    allowed = None
    if allow.get("isEnabled", True) and channels:
        allowed = [{"id": str(c.get("id") or ""), "login": str(c.get("name") or "").lower(),
                    "name": c.get("displayName") or c.get("name") or ""} for c in channels if c.get("id")]
    drops = []
    for d in raw.get("timeBasedDrops") or []:
        benefits = _benefits(d)
        drops.append({"id": str(d.get("id") or ""), "name": d.get("name") or (benefits[0]["name"] if benefits else ""),
                      "required": int(d.get("requiredMinutesWatched") or 0), "subs": int(d.get("requiredSubs") or 0),
                      "starts_at": _iso(d.get("startAt")), "ends_at": _iso(d.get("endAt")), "benefits": benefits,
                      "current": 0, "claimed": False, "instance_id": ""})
    drops.sort(key=lambda d: d["required"])
    return {"id": str(raw.get("id") or ""), "name": raw.get("name") or "", "status": raw.get("status") or "",
            "game": game.get("displayName") or game.get("name") or "", "game_id": str(game.get("id") or ""),
            "game_slug": game.get("slug") or "", "game_image": game.get("boxArtURL") or "",
            "image": raw.get("imageURL") or "", "starts_at": _iso(raw.get("startAt")), "ends_at": _iso(raw.get("endAt")),
            "connected": bool(dig(raw, "self", "isAccountConnected")), "link_url": raw.get("accountLinkURL") or "",
            "details_url": _web_link(raw.get("detailsURL")),
            "allowed": allowed, "drops": drops}


class TwitchError(Exception):
    """Twitch said no, or couldn't be reached."""


class SignInNeeded(TwitchError):
    """The saved sign-in doesn't work any more."""


class Blocked(TwitchError):
    """This network blocks the address Twitch counts watch time on (an ad blocker does that)."""

    def __init__(self, host):
        super().__init__(f"Your network blocks {host}, so Twitch doesn't count your watch time.")
        self.host = host


def is_blocked(host):
    """True when the name has no address here, or one that leads nowhere (0.0.0.0), as DNS blockers answer."""
    try:
        found = {entry[4][0] for entry in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)}
    except OSError:
        return True
    return not any(ipaddress.ip_address(address.split("%")[0]).is_global for address in found)


def new_device_id():
    return secrets.token_hex(16)


def http(method, url, data=None, headers=None, timeout=20):
    """(status, body bytes). A non-2xx answer is returned, not raised; no connection raises TwitchError."""
    request = urllib.request.Request(url, data=data, method=method, headers=dict(headers or {}))
    request.add_header("Accept-Encoding", "gzip, deflate")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            status, body, encoding = response.status, response.read(), response.headers.get("Content-Encoding", "")
    except urllib.error.HTTPError as exc:
        status, body, encoding = exc.code, exc.read() or b"", exc.headers.get("Content-Encoding", "") if exc.headers else ""
    except (urllib.error.URLError, OSError) as exc:
        raise TwitchError(f"Twitch can't be reached: {getattr(exc, 'reason', exc)}") from exc
    if encoding == "gzip":
        body = gzip.decompress(body)
    elif encoding == "deflate":
        body = zlib.decompress(body)
    return status, body


def _oauth(path, fields, device_id):
    status, body = http("POST", f"https://id.twitch.tv/oauth2/{path}", urllib.parse.urlencode(fields).encode(), {
        "Accept": "application/json", "Content-Type": "application/x-www-form-urlencoded",
        "Client-Id": CLIENT_ID_TV, "Origin": "https://android.tv.twitch.tv", "Referer": "https://android.tv.twitch.tv/",
        "User-Agent": UA_TV, "X-Device-Id": device_id,
    })
    try:
        data = json.loads(body or b"{}")
    except ValueError:
        data = {}
    return status, data if isinstance(data, dict) else {}


def start_device_login(device_id):
    """Ask Twitch for a code to type at twitch.tv/activate.

    Returns {device_code, user_code, verification_uri, interval, expires_in}.
    """
    status, data = _oauth("device", {"client_id": CLIENT_ID_TV, "scopes": SCOPES}, device_id)
    if status != 200 or not data.get("user_code"):
        raise TwitchError(f"Twitch didn't give a sign-in code ({status}).")
    data.setdefault("verification_uri", "https://www.twitch.tv/activate")
    data.setdefault("interval", 5)
    data.setdefault("expires_in", 1800)
    return data


def poll_device_login(device_id, device_code):
    """The token once the code was entered, else None (still waiting). Raises TwitchError when it expired."""
    status, data = _oauth("token", {
        "client_id": CLIENT_ID_TV, "device_code": device_code,
        "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
    }, device_id)
    if status == 200 and data.get("access_token"):
        return data
    message = str(data.get("message") or "")
    if "pending" in message or "slow_down" in message or status == 400 and not message:
        return None
    if "expired" in message or "invalid device code" in message.lower():
        raise TwitchError("The code expired. Start the sign-in again.")
    if "denied" in message:
        raise TwitchError("The sign-in was cancelled on Twitch.")
    return None


def refresh_token(device_id, refresh):
    status, data = _oauth("token", {"client_id": CLIENT_ID_TV, "grant_type": "refresh_token",
                                    "refresh_token": refresh}, device_id)
    if status == 200 and data.get("access_token"):
        return data
    raise SignInNeeded("Twitch sign-in expired. Sign in again.")


def validate(token):
    """{login, user_id} of the account this token belongs to. Raises SignInNeeded when it doesn't work."""
    status, body = http("GET", "https://id.twitch.tv/oauth2/validate", headers={"Authorization": f"OAuth {token}"})
    if status == 401:
        raise SignInNeeded("Twitch sign-in expired. Sign in again.")
    if status != 200:
        raise TwitchError(f"Twitch didn't answer the sign-in check ({status}).")
    data = json.loads(body)
    return {"login": data.get("login", ""), "user_id": str(data.get("user_id", "")),
            "scopes": [str(s) for s in data.get("scopes") or []]}


def send_chat(token, login, channel, text, timeout=12):
    """Type one line in a channel's chat, over a connection of its own. Raises TwitchError with Twitch's reason."""
    text = " ".join(str(text).split())[:450]
    if not re.fullmatch(r"\w{1,25}", channel, re.ASCII) or not text:
        raise TwitchError("Nothing to send.")
    sent, buffer, deadline = False, b"", time.monotonic() + timeout
    try:
        with socket.create_connection(("irc.chat.twitch.tv", 6697), timeout=timeout) as raw, \
                ssl.create_default_context().wrap_socket(raw, server_hostname="irc.chat.twitch.tv") as chat:
            chat.sendall(f"CAP REQ :twitch.tv/commands\r\nPASS oauth:{token}\r\nNICK {login}\r\n".encode())
            while time.monotonic() < deadline:
                chat.settimeout(max(0.1, deadline - time.monotonic()))
                chunk = chat.recv(65536)
                if not chunk:
                    break
                buffer += chunk
                *lines, buffer = buffer.split(b"\r\n")
                for line in (raw_line.decode("utf-8", "replace") for raw_line in lines):
                    if line.startswith("PING"):
                        chat.sendall(f"PONG{line[4:]}\r\n".encode())
                    elif not sent and re.match(r":\S+ 001 ", line):
                        chat.sendall(f"PRIVMSG #{channel} :{text}\r\n".encode())
                        sent = True
                    elif not sent and " NOTICE * :" in line:
                        raise SignInNeeded("Twitch sign-in expired. Sign in again.")
                    elif sent and f" USERSTATE #{channel}" in line:  # Twitch's answer to a line it took
                        return
                    elif sent and f" NOTICE #{channel} :" in line:
                        raise TwitchError(line.split(f" NOTICE #{channel} :", 1)[1])
    except OSError as exc:
        if not sent:
            raise TwitchError(f"Twitch chat can't be reached: {exc}") from exc
    if sent:
        raise TwitchError("Twitch didn't confirm it. Look in the chat before you send it again.")
    raise TwitchError("Twitch chat didn't answer.")


def dig(data, *path, default=None):
    for key in path:
        if isinstance(data, dict):
            data = data.get(key)
        elif isinstance(data, list) and isinstance(key, int) and -len(data) <= key < len(data):
            data = data[key]
        else:
            return default
        if data is None:
            return default
    return data


class TwitchClient:
    """API calls for one signed-in account."""

    def __init__(self, token, device_id, user_id, login):
        self.token = token
        self.device_id = device_id
        self.user_id = str(user_id)
        self.login = login
        self.session_id = secrets.token_hex(8)
        self._spade_url = ("", 0.0)

    # ---- GQL -----------------------------------------------------------------------------

    def _gql_body(self, name, variables):
        body = {"operationName": name, "extensions": {"persistedQuery": {"version": 1, "sha256Hash": OPS[name]}}}
        if variables is not None:
            body["variables"] = variables
        return body

    def gql(self, name, variables=None):
        """One operation's "data", or raise TwitchError."""
        answer = self._post_gql(self._gql_body(name, variables))
        return self._data(name, answer)

    def query(self, text, variables=None):
        """A plain GraphQL query (for public data that has no saved operation)."""
        body = {"query": text}
        if variables:
            body["variables"] = variables
        return self._data("query", self._post_gql(body))

    def gql_many(self, calls):
        """Several operations in one request: a list of their "data" (None where one failed)."""
        if not calls:
            return []
        answer = self._post_gql([self._gql_body(name, variables) for name, variables in calls])
        if not isinstance(answer, list):
            answer = [answer]
        results = []
        for (name, _), item in zip(calls, answer):
            try:
                results.append(self._data(name, item))
            except TwitchError:
                results.append(None)
        return results + [None] * (len(calls) - len(results))

    @staticmethod
    def _data(name, item):
        if not isinstance(item, dict):
            raise TwitchError(f"{name}: no answer")
        errors = item.get("errors") or []
        if errors and not item.get("data"):
            raise TwitchError(f"{name}: {errors[0].get('message', 'error')}")
        data = item.get("data") or {}
        if errors and isinstance(data, dict):
            # an answer with gaps: keep the reason, for callers that need the missing part
            data["__errors"] = [str(e.get("message") or e) for e in errors if e][:3]
        return data

    def _post_gql(self, body):
        status, raw = http("POST", GQL_URL, json.dumps(body, separators=(",", ":")).encode(), {
            "Authorization": f"OAuth {self.token}", "Client-Id": CLIENT_ID_TV, "Client-Session-Id": self.session_id,
            "Client-Version": CLIENT_VERSION, "X-Device-Id": self.device_id, "User-Agent": UA_WEB,
            "Content-Type": "application/json",
        })
        if status == 401:
            raise SignInNeeded("Twitch sign-in expired. Sign in again.")
        if status != 200:
            raise TwitchError(f"Twitch answered {status}")
        try:
            return json.loads(raw)
        except ValueError as exc:
            raise TwitchError("Twitch sent something unreadable") from exc

    # ---- what the miner asks -------------------------------------------------------------

    def follows(self):
        """Every followed channel: [{id, login, name}]."""
        channels, cursor = [], ""
        for _ in range(50):  # 5,000 follows at most
            data = self.gql("ChannelFollows", {"limit": 100, "order": "ASC", "cursor": cursor})
            follows = dig(data, "user", "follows") or {}
            for edge in follows.get("edges") or []:
                node = edge.get("node") or {}
                if node.get("id") and node.get("login"):
                    channels.append({"id": str(node["id"]), "login": node["login"].lower(),
                                     "name": node.get("displayName") or node["login"]})
                cursor = edge.get("cursor") or cursor
            if not dig(follows, "pageInfo", "hasNextPage"):
                break
        return channels

    def channel_details(self, logins):
        """{login: {id, name, image, live, viewers, game, last_live}} of the channels that exist."""
        out = {}
        for start in range(0, len(logins), 100):
            data = self.query("query($logins: [String!]) { users(logins: $logins) { id login displayName profileImageURL(width: 50) "
                              "stream { id viewersCount game { name } } lastBroadcast { startedAt } } }",
                              {"logins": logins[start:start + 100]})
            for user in data.get("users") or []:
                if user and user.get("id") and user.get("login"):
                    stream = user.get("stream")
                    out[user["login"].lower()] = {
                        "id": str(user["id"]), "name": user.get("displayName") or user["login"],
                        "image": user.get("profileImageURL") or "", "live": bool(stream),
                        "viewers": dig(stream, "viewersCount"), "game": dig(stream, "game", "name") or "",
                        "last_live": dig(user, "lastBroadcast", "startedAt") or ""}
        return out

    def set_follow(self, channel_id, follow):
        """Follow (without Twitch's own notifications) or unfollow a channel. Raises TwitchError when Twitch refuses."""
        name = "FollowButton_FollowUser" if follow else "FollowButton_UnfollowUser"
        target = {"targetID": str(channel_id), **({"disableNotifications": True} if follow else {})}
        data = self.gql(name, {"input": target})
        answer = data.get("followUser" if follow else "unfollowUser")
        problem = dig(answer, "error", "code") or next(iter(data.get("__errors") or []), "")
        if problem or not isinstance(answer, dict):
            raise TwitchError(str(problem or "Twitch didn't confirm it"))

    def points_contexts(self, logins):
        """{login: {"balance": int|None, "claim_id": str|None, "points_enabled": bool, "bonus": float}} in batches.
        bonus: how much extra a sub gives per minute there (0.2 for tier 1, 0 without one)."""
        out = {}
        for start in range(0, len(logins), 20):
            chunk = logins[start:start + 20]
            for login, data in zip(chunk, self.gql_many([("ChannelPointsContext", {"channelLogin": l}) for l in chunk])):
                if data is None:
                    continue
                points = dig(data, "community", "channel", "self", "communityPoints") or {}
                settings = dig(data, "community", "channel", "communityPointsSettings") or {}
                out[login] = {"balance": points.get("balance"), "claim_id": dig(points, "availableClaim", "id"),
                              "points_enabled": settings.get("isEnabled", True) is not False,
                              "bonus": sum(float(m.get("factor") or 0) for m in points.get("activeMultipliers") or []
                                           if isinstance(m, dict)),
                              "goals": [g for g in settings.get("goals") or [] if isinstance(g, dict)]}
        return out

    # Twitch's own rewards every channel can switch on; the rest are the channel's custom rewards.
    AUTO_REWARDS = {"SEND_HIGHLIGHTED_MESSAGE": "Highlight my message",
                    "SINGLE_MESSAGE_BYPASS_SUB_MODE": "Send a message in sub-only mode",
                    "RANDOM_SUB_EMOTE_UNLOCK": "Unlock a random sub emote",
                    "CHOSEN_SUB_EMOTE_UNLOCK": "Choose an emote to unlock",
                    "CHOSEN_MODIFIED_SUB_EMOTE_UNLOCK": "Modify a single emote"}

    def channel_rewards(self, login):
        """What a channel sells for its points: {enabled, name, balance, rewards: [{id, title, cost, image, color,
        prompt, available, paused, sold_out, sub_only, auto}]}, cheapest first."""
        data = self.gql("ChannelPointsContext", {"channelLogin": login})
        channel = dig(data, "community", "channel") or {}
        settings = channel.get("communityPointsSettings") or {}
        rewards = []
        for r in settings.get("automaticRewards") or []:
            cost = r.get("cost") or r.get("defaultCost") or 0
            if r.get("isEnabled") and cost > 0 and r.get("type") in self.AUTO_REWARDS:
                rewards.append({"id": "auto:" + r["type"], "title": self.AUTO_REWARDS[r["type"]], "cost": int(cost),
                                "image": "", "color": r.get("backgroundColor") or "", "prompt": "", "available": True,
                                "paused": False, "sold_out": False, "sub_only": False, "auto": True})
        for r in settings.get("customRewards") or []:
            if not r.get("isEnabled") or (r.get("pricingType") or "POINTS") != "POINTS" or not r.get("id"):
                continue
            image = r.get("image") or r.get("defaultImage") or {}
            paused, sold_out = bool(r.get("isPaused")), r.get("isInStock") is False
            rewards.append({"id": str(r["id"]), "title": r.get("title") or "", "cost": int(r.get("cost") or 0),
                            "image": image.get("url2x") or image.get("url") or "", "color": r.get("backgroundColor") or "",
                            "prompt": r.get("prompt") or "", "available": not paused and not sold_out,
                            "paused": paused, "sold_out": sold_out, "sub_only": bool(r.get("isSubOnly")), "auto": False})
        rewards.sort(key=lambda r: (r["cost"], r["title"].lower()))
        return {"enabled": settings.get("isEnabled", True) is not False, "name": settings.get("name") or "",
                "balance": dig(channel, "self", "communityPoints", "balance"), "rewards": rewards}

    def live_streams(self, channel_ids):
        """{channel id: stream id} for the channels that are live now."""
        live = {}
        for start in range(0, len(channel_ids), 20):
            chunk = channel_ids[start:start + 20]
            for cid, data in zip(chunk, self.gql_many([("WithIsStreamLiveQuery", {"id": c}) for c in chunk])):
                stream_id = dig(data, "user", "stream", "id")
                if stream_id:
                    live[cid] = str(stream_id)
        return live

    def stream_info(self, login):
        """{broadcast_id, game, game_id, title, viewers} of a live channel, else None."""
        data = self.gql("VideoPlayerStreamInfoOverlayChannel", {"channel": login})
        stream = dig(data, "user", "stream")
        if not stream:
            return None
        game = dig(data, "user", "broadcastSettings", "game") or {}
        return {"broadcast_id": str(stream.get("id") or ""), "game": game.get("name") or game.get("displayName") or "",
                "game_id": str(game.get("id") or ""), "title": dig(data, "user", "broadcastSettings", "title") or "",
                "viewers": stream.get("viewersCount") or 0}

    def claim_points(self, channel_id, claim_id):
        self.gql("ClaimCommunityPoints", {"input": {"channelID": channel_id, "claimID": claim_id}})

    def goal_contributions(self, login):
        """{goal id: points this account gave it this stream}."""
        data = self.gql("UserPointsContribution", {"channelLogin": login})
        found = dig(data, "user", "channel", "self", "communityPoints", "goalContributions") or []
        return {str(dig(g, "goal", "id")): int(g.get("userPointsContributedThisStream") or 0) for g in found}

    def give_to_goal(self, channel_id, goal_id, points):
        data = self.gql("ContributeCommunityPointsCommunityGoal", {"input": {
            "amount": int(points), "channelID": channel_id, "goalID": goal_id, "transactionID": secrets.token_hex(16)}})
        error = (data.get("contributeCommunityPointsCommunityGoal") or {}).get("error")
        if error:
            raise TwitchError((error.get("code") if isinstance(error, dict) else str(error)) or "Twitch refused it")

    def claim_moment(self, moment_id):
        self.gql("CommunityMomentCallout_Claim", {"input": {"momentID": moment_id}})

    def join_raid(self, raid_id):
        self.gql("JoinRaid", {"input": {"raidID": raid_id}})

    def make_prediction(self, event_id, outcome_id, points):
        data = self.gql("MakePrediction", {"input": {"eventID": event_id, "outcomeID": outcome_id, "points": int(points),
                                                     "transactionID": secrets.token_hex(16)}})
        error = (data.get("makePrediction") or {}).get("error")
        if error:
            raise TwitchError(error.get("code") or "Twitch refused the prediction")

    # ---- drops -------------------------------------------------------------------------------

    # The drops calls send their query text: Twitch changed the saved (persisted) versions, which
    # stopped returning the campaign list. These field names are checked against Twitch's schema.
    _CAMPAIGN_FIELDS = ("id name status startAt endAt imageURL accountLinkURL detailsURL self{isAccountConnected} "
                        "game{id displayName slug boxArtURL}")
    _DASHBOARD = "query{currentUser{id dropCampaigns{" + _CAMPAIGN_FIELDS + "}}}"
    _DETAILS = ("query($user:ID!,$id:ID!){user(id:$user){dropCampaign(id:$id){" + _CAMPAIGN_FIELDS +
                " allow{isEnabled channels{id name displayName}} timeBasedDrops{id name requiredMinutesWatched"
                " requiredSubs startAt endAt benefitEdges{benefit{id name imageAssetURL}}}}}}")
    _INVENTORY = ("query{currentUser{inventory{dropCampaignsInProgress{id timeBasedDrops{id "
                  "self{currentMinutesWatched dropInstanceID isClaimed}}} "
                  "gameEventDrops{id name imageURL lastAwardedAt totalCount game{name}}}}}")
    _CLAIM = "mutation($input:ClaimDropRewardsInput!){claimDropRewards(input:$input){status}}"

    def query_many(self, text, variable_sets):
        """One query text with several variable sets in one request: their "data" (None where one failed)."""
        if not variable_sets:
            return []
        answer = self._post_gql([{"query": text, "variables": v} for v in variable_sets])
        if not isinstance(answer, list):
            answer = [answer]
        results = []
        for item in answer:
            try:
                results.append(self._data("query", item))
            except TwitchError:
                results.append(None)
        return results + [None] * (len(variable_sets) - len(results))

    _DETAIL_FIELDS = (" allow{isEnabled channels{id name displayName}} timeBasedDrops{id name requiredMinutesWatched"
                      " requiredSubs startAt endAt benefitEdges{benefit{id name imageAssetURL}}}")
    _IN_PROGRESS = ("query{currentUser{inventory{dropCampaignsInProgress{" + _CAMPAIGN_FIELDS
                    + _DETAIL_FIELDS + "}}}}")
    _CHANNEL_CAMPAIGNS = ("query($id:ID!){channelDropCampaignsProgress(channelID:$id){id name startAt endAt "
                          "game{id name}}}")
    _GAME_CAMPAIGNS = "query($name:String!){game(name:$name){activeDropCampaigns{" + _CAMPAIGN_FIELDS + "}}}"
    _VIEWER_CAMPAIGNS = ("query($id:ID!){channel(id:$id){viewerDropCampaigns{" + _CAMPAIGN_FIELDS
                         + _DETAIL_FIELDS + "}}}")
    _ROOT_DETAILS = "query($id:ID!){dropCampaign(id:$id){" + _CAMPAIGN_FIELDS + _DETAIL_FIELDS + "}}"
    _DROP_STREAMS = ("query($c:Cursor){streams(first:30,after:$c,options:{systemFilters:[DROPS_ENABLED]}){"
                     "edges{cursor node{broadcaster{id} game{id name}}} pageInfo{hasNextPage}}}")

    def drop_game_channels(self, pages=10):
        """{game name: channel id}: the biggest stream with drops on, for every game that has one live now."""
        out, cursor = {}, None
        for _ in range(pages):
            data = self.query(self._DROP_STREAMS, {"c": cursor})
            streams = dig(data, "streams") or {}
            for edge in streams.get("edges") or []:
                node = edge.get("node") or {}
                game, channel = dig(node, "game", "name"), dig(node, "broadcaster", "id")
                if game and channel:
                    out.setdefault(game, str(channel))
                cursor = edge.get("cursor") or cursor
            if not dig(streams, "pageInfo", "hasNextPage") or not cursor:
                break
        return out

    def drop_campaigns(self, channel_ids=(), games=()):
        """Running and upcoming campaigns with their drops: [parse_campaign dicts].

        Twitch's full list stays empty for some sign-ins; then the campaigns come from the inventory
        (started ones), the live channels given (what runs on them) and the games given.
        """
        self.last_dashboard = {}
        data = self.query(self._DASHBOARD)
        every = dig(data, "currentUser", "dropCampaigns")
        if isinstance(every, list):
            for c in every:
                status = str(c.get("status") or "?").upper()
                self.last_dashboard[status] = self.last_dashboard.get(status, 0) + 1
            listed = [c for c in every if c.get("id") and str(c.get("status") or "").upper() in ("ACTIVE", "UPCOMING")]
            return self._campaign_details(listed)
        if dig(data, "currentUser") is None:
            reason = "; ".join(data.get("__errors") or []) or "not signed in for this"
            raise TwitchError(f"Twitch didn't give the drops list: {reason}")

        found = {}  # id: short campaign
        full = {}   # id: campaign with its drops
        inventory = self.query(self._IN_PROGRESS)
        for c in dig(inventory, "currentUser", "inventory", "dropCampaignsInProgress") or []:
            if c.get("id"):
                full[str(c["id"])] = c
        self.last_dashboard["in progress"] = len(full)
        # What runs on each channel: with its drops when Twitch shares them, else just the campaign.
        ids = list(dict.fromkeys(str(i) for i in channel_ids))[:150]
        seen, bare = set(), []
        for start in range(0, len(ids), 30):
            chunk = ids[start:start + 30]
            for channel, answer in zip(chunk, self.query_many(self._VIEWER_CAMPAIGNS, [{"id": i} for i in chunk])):
                listed = dig(answer or {}, "channel", "viewerDropCampaigns")
                if not isinstance(listed, list):
                    bare.append(channel)
                    continue
                for c in listed:
                    if c.get("id"):
                        seen.add(str(c["id"]))
                        target = full if c.get("timeBasedDrops") else found
                        target.setdefault(str(c["id"]), c)
        for start in range(0, len(bare), 30):
            chunk = bare[start:start + 30]
            for answer in self.query_many(self._CHANNEL_CAMPAIGNS, [{"id": i} for i in chunk]):
                for c in dig(answer or {}, "channelDropCampaignsProgress") or []:
                    if c.get("id"):
                        seen.add(str(c["id"]))
                        found.setdefault(str(c["id"]), dict(c, status="ACTIVE"))
        self.last_dashboard["on live channels"] = len(seen)
        seen = 0
        for answer in self.query_many(self._GAME_CAMPAIGNS, [{"name": g} for g in list(games)[:20]]):
            for c in dig(answer or {}, "game", "activeDropCampaigns") or []:
                if c.get("id"):
                    seen += 1
                    found.setdefault(str(c["id"]), c)
        self.last_dashboard["for your games"] = seen
        if not full and not found and (data.get("__errors") or inventory.get("__errors")):
            raise TwitchError("Twitch didn't give the drops list: " + "; ".join(
                (data.get("__errors") or []) + (inventory.get("__errors") or [])))
        listed = [c for i, c in found.items() if i not in full]
        campaigns = [parse_campaign(c) for c in full.values()] + self._campaign_details(listed)
        self.last_dashboard["without details"] = sum(1 for c in campaigns if not c["drops"])
        return campaigns

    def _campaign_details(self, listed):
        campaigns = []
        for start in range(0, len(listed), 20):
            chunk = listed[start:start + 20]
            answers = self.query_many(self._DETAILS, [{"user": str(self.user_id), "id": str(c["id"])} for c in chunk])
            missing = [i for i, data in enumerate(answers) if not dig(data, "user", "dropCampaign", "timeBasedDrops")]
            # a second place Twitch keeps a campaign's details
            for i, data in zip(missing, self.query_many(self._ROOT_DETAILS, [{"id": str(chunk[i]["id"])} for i in missing])):
                if dig(data, "dropCampaign", "timeBasedDrops"):
                    answers[i] = {"user": {"dropCampaign": data["dropCampaign"]}}
            for short, data in zip(chunk, answers):
                raw = dig(data, "user", "dropCampaign")
                if raw and raw.get("id"):
                    campaigns.append(parse_campaign(raw))
                else:
                    # When the details don't come, still show the campaign with what the list says.
                    parsed = parse_campaign(short)
                    if "self" not in short:
                        parsed["connected"] = True  # unknown: watching shows soon enough
                    campaigns.append(parsed)
        return campaigns

    def drop_inventory(self):
        """({drop id: {current, claimed, instance_id}}, [claimed drop {id, name, image, game, at}])."""
        data = self.query(self._INVENTORY)
        inventory = dig(data, "currentUser", "inventory") or {}
        progress = {}
        for campaign in inventory.get("dropCampaignsInProgress") or []:
            for d in campaign.get("timeBasedDrops") or []:
                me = d.get("self") or {}
                progress[str(d.get("id"))] = {"current": int(me.get("currentMinutesWatched") or 0),
                                             "claimed": bool(me.get("isClaimed")),
                                             "instance_id": me.get("dropInstanceID") or "",
                                             "campaign_id": str(campaign.get("id") or "")}
        claimed = [{"id": str(e.get("id") or ""), "name": e.get("name") or "", "image": e.get("imageURL") or "",
                    "game": dig(e, "game", "name") or "", "at": _iso(e.get("lastAwardedAt")), "count": int(e.get("totalCount") or 0)}
                   for e in inventory.get("gameEventDrops") or [] if e.get("id")]
        return progress, claimed

    def claim_drop(self, instance_id):
        """True when the reward is (or already was) claimed."""
        data = self.query(self._CLAIM, {"input": {"dropInstanceID": instance_id}})
        status = str(dig(data, "claimDropRewards", "status") or "").upper()
        self.last_claim_status = status or "; ".join(data.get("__errors") or [])
        if not status and data.get("__errors"):
            raise TwitchError("; ".join(data["__errors"]))
        return status in ("ELIGIBLE_FOR_ALL", "DROP_INSTANCE_ALREADY_CLAIMED")

    def drop_streams(self, game_name, limit=30):
        """Live channels streaming a game with drops on: [{id, login, name, viewers}], most viewers first."""
        data = self.query("query($name:String!,$first:Int!){game(name:$name){streams(first:$first,"
                          "options:{systemFilters:[DROPS_ENABLED]}){edges{node{viewersCount "
                          "broadcaster{id login displayName}}}}}}", {"name": game_name, "first": limit})
        out = []
        for edge in dig(data, "game", "streams", "edges") or []:
            node = edge.get("node") or {}
            who = node.get("broadcaster") or {}
            if who.get("id") and who.get("login"):
                out.append({"id": str(who["id"]), "login": who["login"].lower(),
                            "name": who.get("displayName") or who["login"], "viewers": int(node.get("viewersCount") or 0)})
        return out

    def channels_by_login(self, logins):
        """{login: {id, login, name, live}} for the Twitch channels that exist."""
        out = {}
        logins = [str(l).lower() for l in logins if l]
        for start in range(0, len(logins), 100):
            data = self.query("query($l:[String!]){users(logins:$l){id login displayName stream{id}}}",
                              {"l": logins[start:start + 100]})
            for user in data.get("users") or []:
                if user and user.get("id"):
                    out[str(user["login"]).lower()] = {"id": str(user["id"]), "login": user["login"],
                                                       "name": user.get("displayName") or user["login"],
                                                       "live": bool(dig(user, "stream", "id"))}
        return out

    def stream_games(self, channel_ids, viewers=False):
        """{channel id: (game id, game name)} for live channels; with viewers, (game id, game name, viewers)."""
        out = {}
        for start in range(0, len(channel_ids), 100):
            chunk = channel_ids[start:start + 100]
            data = self.query("query($ids:[ID!]){users(ids:$ids){id stream{id viewersCount game{id displayName}}}}",
                              {"ids": chunk})
            for user in data.get("users") or []:
                game = dig(user or {}, "stream", "game") or {}
                if user and game.get("id"):
                    found = (str(game["id"]), game.get("displayName") or "")
                    if viewers:
                        found += (int(dig(user, "stream", "viewersCount") or 0),)
                    out[str(user["id"])] = found
        return out

    def gift_subs(self):
        """Subscriptions gifted to this account: [{id, channel, channel_id, gifter, tier, ends_at, kind}]."""
        return self._subscription_benefits("GIFT")

    def all_subs(self):
        """Every subscription of this account (gifts, Prime, paid), or None when Twitch won't list them."""
        try:
            return self._subscription_benefits("ALL")
        except TwitchError:
            return None

    def _subscription_benefits(self, kind_filter):
        subs, cursor = [], ""
        for _ in range(20):
            data = self.gql("SubscriptionsManagement_SubscriptionBenefits",
                            {"cursor": cursor, "filter": kind_filter, "limit": 100, "platform": "WEB"})
            pages = dig(data, "currentUser", "subscriptionBenefits") or {}
            for edge in pages.get("edges") or []:
                node = edge.get("node") or {}
                user = node.get("user") or {}
                ends = node.get("endsAt") or node.get("renewsAt")
                if not ends or not user.get("login"):
                    continue
                tier = str(node.get("tier") or "")
                gifter = dig(node, "gift", "gifter", "displayName") or ""
                is_gift = kind_filter == "GIFT" or bool(gifter) or bool(dig(node, "gift", "isGift"))
                kind = "gift" if is_gift else "prime" if node.get("purchasedWithPrime") else "paid"
                subs.append({
                    "id": str(node.get("id") or ""), "channel": user.get("displayName") or user["login"],
                    "channel_id": str(user.get("id") or ""), "ends_at": ends, "gifter": gifter, "kind": kind,
                    "renews": bool(node.get("renewsAt")) and not node.get("endsAt"),
                    "tier": f"Tier {tier[0]}" if tier[:1].isdigit() else (dig(node, "product", "displayName") or ""),
                })
                cursor = edge.get("cursor") or cursor
            if not dig(pages, "pageInfo", "hasNextPage"):
                break
        return subs

    # Only subscriptions are asked for, and no prices.
    _BOUGHT_SUBS = ("query($id:ID!,$after:Cursor){currentUser{paymentTransactions(first:100,after:$after,"
                    "criteria:{userID:$id,type:SUBSCRIPTIONS}){edges{cursor node{id purchasedAt isGift "
                    "product{type name tier owner{login displayName}}}} pageInfo{hasNextPage}}}}")
    _ENDED_SUBS = ("query($after:Cursor){currentUser{expiredSubscriptions(first:100,after:$after){edges{cursor node{id "
                   "product{type name tier owner{login displayName}}}} pageInfo{hasNextPage}}}}")

    def _past_subs(self, text, field, variables):
        out, cursor = [], None
        for _ in range(30):
            data = self.query(text, dict(variables, after=cursor))
            page = dig(data, "currentUser", field)
            if not isinstance(page, dict):
                raise TwitchError((data.get("__errors") or ["Twitch gave no list"])[0])
            edges = page.get("edges") or []
            for edge in edges:
                node = (edge or {}).get("node") or {}
                product = node.get("product") or {}
                owner = product.get("owner") or {}
                if not node.get("id") or not owner.get("login"):
                    continue
                tier = str(product.get("tier") or "")
                prime = "prime" in f"{product.get('type')} {product.get('name')}".lower().replace(str(owner["login"]).lower(), "")
                out.append({"id": str(node["id"]), "channel": owner.get("displayName") or owner["login"],
                            "tier": f"Tier {tier[0]}" if tier[:1].isdigit() else "", "kind": "prime" if prime else "paid",
                            "at": node.get("purchasedAt") or "", "for_other": bool(node.get("isGift"))})
            after = (edges[-1] or {}).get("cursor") if edges else None
            if not dig(page, "pageInfo", "hasNextPage") or not after or after == cursor:
                break
            cursor = after
        return out

    def bought_subs(self):
        """Subs this account paid for itself, from its payment history: [{id, channel, tier, kind, at}]."""
        return [s for s in self._past_subs(self._BOUGHT_SUBS, "paymentTransactions", {"id": self.user_id})
                if s["at"] and not s["for_other"]]

    def ended_subs(self):
        """Channels this account was subscribed to before; Twitch gives no dates for these."""
        return self._past_subs(self._ENDED_SUBS, "expiredSubscriptions", {})

    # ---- watching ------------------------------------------------------------------------

    def playback_token(self, login):
        data = self.gql("PlaybackAccessToken", {"login": login, "isLive": True, "isVod": False, "vodID": "",
                                                "playerType": "site", "platform": "web"})
        token = data.get("streamPlaybackAccessToken") or {}
        if not token.get("value") or not token.get("signature"):
            raise TwitchError("no playback token")
        return token["value"], token["signature"]

    def lowest_quality_playlist(self, login, value, signature):
        query = urllib.parse.urlencode({"sig": signature, "token": value, "allow_source": "true",
                                        "p": secrets.randbelow(9_000_000) + 1_000_000})
        status, body = http("GET", f"https://usher.ttvnw.net/api/channel/hls/{login}.m3u8?{query}",
                            headers={"User-Agent": UA_WEB})
        if status != 200:
            raise TwitchError(f"no stream playlist ({status})")
        lines = [l.strip() for l in body.decode("utf-8", "replace").splitlines() if l.strip().startswith("http")]
        if not lines:
            raise TwitchError("empty stream playlist")
        return lines[-1]  # the last one is the lowest quality

    def watch_segments(self, playlist_url, seen):
        """Ask for every new piece of the stream, as a player does: Twitch only counts watch time (points and drops)
        for a stream whose pieces are requested. Returns how many were; raises when none came through."""
        status, body = http("GET", playlist_url, headers={"User-Agent": UA_WEB})
        if status != 200:
            raise TwitchError(f"stream playlist {status}")
        lines = body.decode("utf-8", "replace").splitlines()
        segments = [lines[i + 1].strip() for i, line in enumerate(lines[:-1]) if line.startswith("#EXTINF")]
        sent, failed = 0, 0
        for url in segments:
            if url in seen:
                continue
            status, _ = http("HEAD", url, headers={"User-Agent": UA_WEB})
            seen.append(url)
            if status == 200:
                sent += 1
            else:
                failed = status
        del seen[:-200]
        if failed and not sent:
            raise TwitchError(f"stream pieces refused ({failed})")
        return sent

    def spade_url(self):
        url, fetched = self._spade_url
        if url and time.time() - fetched < 3600:
            return url
        status, body = http("GET", "https://www.twitch.tv/", headers={"User-Agent": UA_WEB})
        page = body.decode("utf-8", "replace")
        match = re.search(r"(https://(?:static\.twitchcdn\.net|assets\.twitch\.tv)/config/settings\.[^\"']*?\.js)", page)
        if status != 200 or not match:
            raise TwitchError("can't find Twitch's watch-time address")
        status, body = http("GET", match.group(1), headers={"User-Agent": UA_WEB})
        found = re.search(r'"spade_url":"(.*?)"', body.decode("utf-8", "replace"))
        if status != 200 or not found:
            raise TwitchError("can't find Twitch's watch-time address")
        self._spade_url = (found.group(1), time.time())
        return found.group(1)

    def check_watch_time(self):
        """Raises when the address Twitch counts watch time on can't be reached. Sends nothing."""
        host = urllib.parse.urlsplit(self.spade_url()).hostname or ""
        if is_blocked(host):
            raise Blocked(host)
        try:
            socket.create_connection((host, 443), timeout=10).close()
        except OSError:
            raise TwitchError(f"Your network can't reach {host}, so Twitch doesn't count your watch time.") from None

    def minute_watched(self, channel_id, login, broadcast_id, game="", game_id=""):
        """Tell Twitch this account watched a minute. True when Twitch accepted it."""
        properties = {"channel_id": channel_id, "broadcast_id": broadcast_id, "player": "site",
                      "user_id": int(self.user_id) if self.user_id.isdigit() else self.user_id,
                      "live": True, "channel": login}
        if game and game_id:
            properties["game"], properties["game_id"] = game, game_id
        payload = json.dumps([{"event": "minute-watched", "properties": properties}], separators=(",", ":"))
        data = urllib.parse.urlencode({"data": base64.b64encode(payload.encode()).decode()}).encode()
        url = self.spade_url()
        try:
            status, _ = http("POST", url, data, {"User-Agent": UA_WEB, "Content-Type": "application/x-www-form-urlencoded"})
        except TwitchError:
            # the stream itself just came through, so it isn't the whole connection that's down
            host = urllib.parse.urlsplit(url).hostname or ""
            if is_blocked(host):
                raise Blocked(host) from None
            raise
        if status != 204:
            raise TwitchError(f"Twitch refused the watch time ({status})")
        return True

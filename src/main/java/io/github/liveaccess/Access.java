package io.github.liveaccess;

import jakarta.ws.rs.core.Response;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.TreeMap;
import java.util.TreeSet;
import java.util.concurrent.TimeUnit;
import java.util.function.Predicate;
import java.util.stream.Stream;
import org.jboss.logging.Logger;
import org.keycloak.common.util.Time;
import org.keycloak.models.AuthenticatedClientSessionModel;
import org.keycloak.models.ClientModel;
import org.keycloak.models.GroupModel;
import org.keycloak.models.KeycloakContext;
import org.keycloak.models.KeycloakSession;
import org.keycloak.models.KeycloakSessionTask;
import org.keycloak.models.RealmModel;
import org.keycloak.models.RoleModel;
import org.keycloak.models.UserModel;
import org.keycloak.models.UserSessionModel;
import org.keycloak.models.utils.KeycloakModelUtils;
import org.keycloak.services.managers.AuthenticationManager;
import org.keycloak.services.managers.ResourceAdminManager;
import org.keycloak.services.managers.UserSessionManager;

/** Reads who is signed in to which app, and ends that access. Makes no permission checks. */
class Access {

    /** Sessions read per kind (normal, offline). More are left out and reported as cut. */
    static final int MAX_SESSIONS = 5000;

    /** People that one search reads. */
    static final int MAX_FOUND = 20;

    /** Time for logout messages in one request. Below the usual one-minute limit of proxies. */
    private static final int MESSAGE_SECONDS = 20;

    private static final Logger LOG = Logger.getLogger(Access.class);

    private final KeycloakSession session;
    private final RealmModel realm;

    Access(KeycloakSession session, RealmModel realm) {
        this.session = session;
        this.realm = realm;
    }

    /** A role of an app that a person has, and where it comes from. */
    record Right(String role, Set<String> from) {
    }

    /**
     * One person connected to one app, over all of their sessions.
     * "notified" says whether Keycloak can tell the app about a disconnect (it has a back-channel logout address).
     */
    record Link(String user, String client, String clientId, String app, int since, int last, int sessions,
            boolean permanent, boolean notified, List<Right> rights) {

        Link seenIn(int started, int refreshed, boolean offline) {
            return new Link(user, client, clientId, app, Math.min(since, started), Math.max(last, refreshed),
                    sessions + 1, permanent || offline, notified, rights);
        }
    }

    record Snapshot(List<Link> links, Map<String, UserModel> users, boolean cut) {
    }

    /** What one admin may see. The answers are kept: the same people and apps come up in many sessions. */
    static class Sight {
        private final Predicate<UserModel> user;
        private final Predicate<ClientModel> client;
        private final Map<String, Boolean> known = new HashMap<>();

        Sight(Predicate<UserModel> user, Predicate<ClientModel> client) {
            this.user = user;
            this.client = client;
        }

        boolean covers(UserModel model) {
            return known.computeIfAbsent("user " + model.getId(), k -> user.test(model));
        }

        boolean covers(ClientModel model) {
            return known.computeIfAbsent("client " + model.getId(), k -> client.test(model));
        }
    }

    /** The access of the first people whose name, email or username contains the text, however many sessions there are. */
    Snapshot find(String text, Sight sight) {
        Map<String, Link> links = new LinkedHashMap<>();
        Map<String, UserModel> users = new HashMap<>();
        boolean cut = false;
        List<UserModel> found = session.users()
                .searchForUserStream(realm, Map.of(UserModel.SEARCH, "*" + text + "*"), 0, MAX_FOUND).toList();
        for (UserModel user : found) {
            cut |= collect(session.sessions().getUserSessionsStream(realm, user), false, links, users, sight);
            cut |= collect(new UserSessionManager(session).findOfflineSessions(realm, user).stream(), true, links, users, sight);
        }
        return new Snapshot(new ArrayList<>(links.values()), users, cut || found.size() >= MAX_FOUND);
    }

    Snapshot read(Sight sight) {
        Map<String, Link> links = new LinkedHashMap<>();
        Map<String, UserModel> users = new HashMap<>();
        boolean cutNormal = collect(session.sessions().readOnlyStreamUserSessions(realm), false, links, users, sight);
        boolean cutOffline = collect(session.sessions().readOnlyStreamOfflineUserSessions(realm), true, links, users, sight);
        return new Snapshot(new ArrayList<>(links.values()), users, cutNormal || cutOffline);
    }

    /** Returns true if there may be more sessions than were read. */
    private boolean collect(Stream<UserSessionModel> stream, boolean offline,
            Map<String, Link> links, Map<String, UserModel> users, Sight sight) {
        List<UserSessionModel> sessions;
        try (stream) {
            sessions = stream.limit(MAX_SESSIONS).toList();
        }
        for (UserSessionModel userSession : sessions) {
            UserModel user = userSession.getUser();
            if (user == null || !sight.covers(user)) {
                continue;
            }
            users.put(user.getId(), user);
            for (AuthenticatedClientSessionModel clientSession : userSession.getAuthenticatedClientSessions().values()) {
                ClientModel client = clientSession.getClient();
                if (client == null || !sight.covers(client)) {
                    continue;
                }
                String key = user.getId() + " " + client.getId();
                Link link = links.get(key);
                if (link == null) {
                    link = new Link(user.getId(), client.getId(), client.getClientId(), appName(client),
                            Integer.MAX_VALUE, 0, 0, false, isNotified(session, client), rights(user, client));
                }
                links.put(key, link.seenIn(clientSession.getStarted(), userSession.getLastSessionRefresh(), offline));
            }
        }
        return sessions.size() >= MAX_SESSIONS;
    }

    private static boolean isNotified(KeycloakSession session, ClientModel client) {
        String url = ResourceAdminManager.getBackchannelLogoutUrl(session, client);
        return url != null && !url.isBlank();
    }

    private static String appName(ClientModel client) {
        String name = client.getName();
        boolean unnamed = name == null || name.isBlank() || name.startsWith("${");
        return unnamed ? client.getClientId() : name;
    }

    /** The roles of the app that the person has, with where each one comes from. */
    private List<Right> rights(UserModel user, ClientModel client) {
        Set<RoleModel> appRoles = new HashSet<>(client.getRolesStream().toList());
        Map<String, Set<String>> sources = new TreeMap<>();
        if (appRoles.isEmpty()) {
            return List.of();
        }
        for (RoleModel mapped : user.getRoleMappingsStream().toList()) {
            for (RoleModel role : appRoles) {
                if (mapped.hasRole(role)) {
                    String source = mapped.equals(role) ? "given directly" : "role " + mapped.getName();
                    sources.computeIfAbsent(role.getName(), k -> new TreeSet<>()).add(source);
                }
            }
        }
        for (GroupModel member : user.getGroupsStream().toList()) {
            for (GroupModel group = member; group != null; group = group.getParent()) {
                for (RoleModel mapped : group.getRoleMappingsStream().toList()) {
                    for (RoleModel role : appRoles) {
                        if (mapped.hasRole(role)) {
                            sources.computeIfAbsent(role.getName(), k -> new TreeSet<>()).add("group " + group.getName());
                        }
                    }
                }
            }
        }
        List<Right> rights = new ArrayList<>();
        sources.forEach((role, from) -> rights.add(new Right(role, from)));
        return rights;
    }

    /** How many sessions ended, and whether apps were left out because the messages took too long. */
    record Result(int ended, boolean untold) {
    }

    private record SessionId(String id, boolean offline) {

        UserSessionModel find(KeycloakSession session, RealmModel realm) {
            return offline ? session.sessions().getOfflineUserSession(realm, id) : session.sessions().getUserSession(realm, id);
        }
    }

    /** Ends one session. "tell" is false when there is no time left to send logout messages. */
    private interface Ending {
        void end(KeycloakSession session, UserSessionModel userSession, boolean tell);
    }

    /** Ends one person's access to one app, offline access included. */
    Result endForApp(UserModel user, ClientModel client) {
        List<SessionId> found = sessionsOf(user).filter(s -> s.getAuthenticatedClientSessionByClient(client.getId()) != null)
                .map(s -> new SessionId(s.getId(), s.isOffline())).toList();
        Set<String> told = new HashSet<>();
        return endAll(found, (own, userSession, tell) -> {
            RealmModel ownRealm = own.getContext().getRealm();
            ClientModel ownClient = ownRealm.getClientById(client.getId());
            AuthenticatedClientSessionModel clientSession = userSession.getAuthenticatedClientSessionByClient(client.getId());
            if (clientSession == null) {
                return;
            }
            // An offline session can have the same id as the normal one it came from: one message is enough.
            if (tell && told.add(userSession.getId())) {
                tellApp(own, ownClient, clientSession);
            }
            if (userSession.isOffline()) {
                new UserSessionManager(own).removeClientFromOfflineUserSession(ownRealm, userSession, ownClient, userSession.getUser());
            } else {
                clientSession.detachFromUserSession();
            }
        });
    }

    /** Ends all access of one person, and disables them if "block" is set. */
    Result endEverywhere(UserModel user, boolean block) {
        // Saved first and on its own: from here on Keycloak refuses all older tokens, whatever the apps do.
        inOwnTransaction(own -> {
            RealmModel ownRealm = own.getContext().getRealm();
            UserModel ownUser = own.users().getUserById(ownRealm, user.getId());
            if (block) {
                ownUser.setEnabled(false);
            }
            own.users().setNotBeforeForUser(ownRealm, ownUser, Time.currentTime());
        });
        List<SessionId> found = sessionsOf(user).map(s -> new SessionId(s.getId(), s.isOffline())).toList();
        KeycloakContext context = session.getContext();
        return endAll(found, (own, userSession, tell) -> {
            RealmModel ownRealm = own.getContext().getRealm();
            if (tell) {
                AuthenticationManager.backchannelLogout(own, ownRealm, userSession, context.getUri(),
                        context.getConnection(), context.getRequestHeaders(), true);
            } else if (userSession.isOffline()) {
                own.sessions().removeOfflineUserSession(ownRealm, userSession);
            } else {
                own.sessions().removeUserSession(ownRealm, userSession);
            }
        });
    }

    private Stream<UserSessionModel> sessionsOf(UserModel user) {
        return Stream.concat(session.sessions().getUserSessionsStream(realm, user),
                new UserSessionManager(session).findOfflineSessions(realm, user).stream());
    }

    /**
     * Ends each session in a transaction of its own, so that a slow app cannot undo what is already done.
     * When the time for messages is over, the remaining sessions end without one.
     */
    private Result endAll(List<SessionId> found, Ending ending) {
        long stop = System.nanoTime() + TimeUnit.SECONDS.toNanos(MESSAGE_SECONDS);
        List<SessionId> rest = new ArrayList<>();
        for (SessionId id : found) {
            if (System.nanoTime() > stop) {
                rest.add(id);
                continue;
            }
            try {
                inOwnTransaction(own -> end(own, id, ending, true));
            } catch (RuntimeException e) {
                LOG.warn("Could not send the logout messages of a session, ending it without", e);
                rest.add(id);
            }
        }
        if (!rest.isEmpty()) {
            LOG.warnf("%d of %d sessions ended without a logout message to every app", rest.size(), found.size());
            inOwnTransaction(own -> rest.forEach(id -> end(own, id, ending, false)));
        }
        return new Result(found.size(), !rest.isEmpty());
    }

    private static void end(KeycloakSession own, SessionId id, Ending ending, boolean tell) {
        UserSessionModel userSession = id.find(own, own.getContext().getRealm());
        if (userSession != null) {
            ending.end(own, userSession, tell);
        }
    }

    private void inOwnTransaction(KeycloakSessionTask task) {
        KeycloakModelUtils.runJobInTransaction(session.getKeycloakSessionFactory(), session.getContext(), task);
    }

    /** Sends the OIDC back-channel logout message. An app that does not answer must not stop the disconnect. */
    private static void tellApp(KeycloakSession session, ClientModel client, AuthenticatedClientSessionModel clientSession) {
        if (!isNotified(session, client)) {
            return;
        }
        try (Response answer = new ResourceAdminManager(session)
                .logoutClientSessionWithBackchannelLogoutUrl(client, clientSession)) {
            if (answer == null || answer.getStatusInfo().getFamily() != Response.Status.Family.SUCCESSFUL) {
                LOG.warnf("%s did not accept the logout message", client.getClientId());
            }
        } catch (RuntimeException e) {
            LOG.warnf("%s did not accept the logout message", client.getClientId());
        }
    }
}

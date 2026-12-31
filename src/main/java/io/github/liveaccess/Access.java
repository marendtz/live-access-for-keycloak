package io.github.liveaccess;

import jakarta.ws.rs.core.Response;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.Set;
import java.util.TreeMap;
import java.util.TreeSet;
import java.util.stream.Stream;
import org.jboss.logging.Logger;
import org.keycloak.common.util.Time;
import org.keycloak.models.AuthenticatedClientSessionModel;
import org.keycloak.models.ClientModel;
import org.keycloak.models.GroupModel;
import org.keycloak.models.KeycloakSession;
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

    /** People loaded into the user cache in one transaction. */
    private static final int BATCH = 100;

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

    Snapshot read() {
        Map<String, Link> links = new LinkedHashMap<>();
        Map<String, UserModel> users = new HashMap<>();
        boolean cutNormal = collect(session.sessions().readOnlyStreamUserSessions(realm), false, links, users);
        boolean cutOffline = collect(session.sessions().readOnlyStreamOfflineUserSessions(realm), true, links, users);
        return new Snapshot(new ArrayList<>(links.values()), users, cutNormal || cutOffline);
    }

    /** Returns true if there may be more sessions than were read. */
    private boolean collect(Stream<UserSessionModel> stream, boolean offline,
            Map<String, Link> links, Map<String, UserModel> users) {
        List<UserSessionModel> sessions;
        try (stream) {
            sessions = stream.limit(MAX_SESSIONS).toList();
        }
        loadIntoCache(sessions, users);
        for (UserSessionModel userSession : sessions) {
            UserModel user = userSession.getUser();
            if (user == null) {
                continue;
            }
            users.put(user.getId(), user);
            for (AuthenticatedClientSessionModel clientSession : userSession.getAuthenticatedClientSessions().values()) {
                ClientModel client = clientSession.getClient();
                if (client == null) {
                    continue;
                }
                String key = user.getId() + " " + client.getId();
                Link link = links.get(key);
                if (link == null) {
                    link = new Link(user.getId(), client.getId(), client.getClientId(), appName(client),
                            Integer.MAX_VALUE, 0, 0, false, isNotified(client), rights(user, client));
                }
                links.put(key, link.seenIn(clientSession.getStarted(), userSession.getLastSessionRefresh(), offline));
            }
        }
        return sessions.size() >= MAX_SESSIONS;
    }

    /**
     * Fills Keycloak's user cache in small transactions. In a single one, the database layer checks every user
     * loaded so far before each query, so the first read after a restart took minutes with thousands of people.
     */
    private void loadIntoCache(List<UserSessionModel> sessions, Map<String, UserModel> known) {
        List<String> ids = sessions.stream().map(UserSessionModel::getUser).filter(Objects::nonNull)
                .map(UserModel::getId).filter(id -> !known.containsKey(id)).distinct().toList();
        for (int from = 0; from < ids.size(); from += BATCH) {
            List<String> batch = ids.subList(from, Math.min(from + BATCH, ids.size()));
            KeycloakModelUtils.runJobInTransaction(session.getKeycloakSessionFactory(), own -> {
                RealmModel ownRealm = own.realms().getRealm(realm.getId());
                own.getContext().setRealm(ownRealm);
                for (String id : batch) {
                    UserModel user = own.users().getUserById(ownRealm, id);
                    if (user != null) {
                        user.getRoleMappingsStream().count();
                        user.getGroupsStream().count();
                    }
                }
            });
        }
    }

    private boolean isNotified(ClientModel client) {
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

    /** Ends one person's access to one app, offline access included. Returns how many sessions ended. */
    int endForApp(UserModel user, ClientModel client) {
        int ended = 0;
        Set<String> told = new HashSet<>();
        for (UserSessionModel userSession : session.sessions().getUserSessionsStream(realm, user).toList()) {
            AuthenticatedClientSessionModel clientSession = userSession.getAuthenticatedClientSessionByClient(client.getId());
            if (clientSession == null) {
                continue;
            }
            tellApp(client, clientSession);
            told.add(userSession.getId());
            clientSession.detachFromUserSession();
            ended++;
        }
        UserSessionManager offline = new UserSessionManager(session);
        for (UserSessionModel userSession : offline.findOfflineSessions(realm, user)) {
            AuthenticatedClientSessionModel clientSession = userSession.getAuthenticatedClientSessionByClient(client.getId());
            if (clientSession == null) {
                continue;
            }
            // An offline session can have the same id as the normal one it came from: one message is enough.
            if (told.add(userSession.getId())) {
                tellApp(client, clientSession);
            }
            offline.removeClientFromOfflineUserSession(realm, userSession, client, user);
            ended++;
        }
        return ended;
    }

    /** Ends all access of one person. Returns how many sessions ended. */
    int endEverywhere(UserModel user) {
        int ended = 0;
        session.users().setNotBeforeForUser(realm, user, Time.currentTime());
        for (UserSessionModel userSession : session.sessions().getUserSessionsStream(realm, user).toList()) {
            AuthenticationManager.backchannelLogout(session, userSession, true);
            ended++;
        }
        for (UserSessionModel userSession : new UserSessionManager(session).findOfflineSessions(realm, user)) {
            AuthenticationManager.backchannelLogout(session, userSession, true);
            ended++;
        }
        return ended;
    }

    /** Sends the OIDC back-channel logout message. An app that does not answer must not stop the disconnect. */
    private void tellApp(ClientModel client, AuthenticatedClientSessionModel clientSession) {
        if (!isNotified(client)) {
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

package io.github.liveaccess;

import jakarta.ws.rs.BadRequestException;
import jakarta.ws.rs.Consumes;
import jakarta.ws.rs.ForbiddenException;
import jakarta.ws.rs.GET;
import jakarta.ws.rs.NotAuthorizedException;
import jakarta.ws.rs.NotFoundException;
import jakarta.ws.rs.POST;
import jakarta.ws.rs.Path;
import jakarta.ws.rs.Produces;
import jakarta.ws.rs.QueryParam;
import jakarta.ws.rs.core.MediaType;
import jakarta.ws.rs.core.Response;
import java.io.InputStream;
import java.util.ArrayList;
import java.util.List;
import java.util.stream.Stream;
import org.jboss.logging.Logger;
import org.keycloak.common.util.Time;
import org.keycloak.events.admin.OperationType;
import org.keycloak.models.ClientModel;
import org.keycloak.models.Constants;
import org.keycloak.models.KeycloakSession;
import org.keycloak.models.RealmModel;
import org.keycloak.models.UserModel;
import org.keycloak.services.managers.AppAuthManager;
import org.keycloak.services.managers.AuthenticationManager;
import org.keycloak.services.resources.admin.AdminAuth;
import org.keycloak.services.resources.admin.AdminEventBuilder;
import org.keycloak.services.resources.admin.fgap.AdminPermissionEvaluator;
import org.keycloak.services.resources.admin.fgap.AdminPermissions;

/** The page, its files and its API. Every API call is checked here against Keycloak's admin rights. */
public class LiveAccessResource {

    private static final String PAGE_CLIENT = LiveAccessFactory.ID;

    private static final String CONTENT_SECURITY_POLICY = "default-src 'none'; script-src 'self'; style-src 'self'; "
            + "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'";

    private static final Logger LOG = Logger.getLogger(LiveAccessResource.class);

    private final KeycloakSession session;
    private final RealmModel realm;
    private final Access access;

    LiveAccessResource(KeycloakSession session) {
        this.session = session;
        this.realm = session.getContext().getRealm();
        this.access = new Access(session, realm);
    }

    /** Body of disconnect and block. Without a client, disconnect ends all access of the person. */
    public record Order(String user, String client) {
    }

    record Person(String id, String name, boolean you, boolean canManage) {
    }

    record Data(String realm, List<Person> people, List<Access.Link> links, int now, int tokenSeconds, boolean cut) {
    }

    record Ended(int ended) {
    }

    record EndedUntold(int ended, boolean untold) {
    }

    private record Detail(String action, String client) {
    }

    private record Caller(AdminAuth auth, AdminPermissionEvaluator can) {

        boolean is(UserModel user) {
            return auth.getUser().getId().equals(user.getId());
        }
    }

    @GET
    @Produces(MediaType.TEXT_HTML)
    public Response page() {
        return file("index.html", "text/html; charset=utf-8");
    }

    @GET
    @Path("app.js")
    public Response script() {
        return file("app.js", "text/javascript; charset=utf-8");
    }

    @GET
    @Path("style.css")
    public Response style() {
        return file("style.css", "text/css; charset=utf-8");
    }

    @GET
    @Path("data")
    @Produces(MediaType.APPLICATION_JSON)
    public Response data(@QueryParam("search") String search) {
        Caller caller = caller();
        Access.Sight sight = new Access.Sight(caller.can().users()::canView, caller.can().clients()::canView);
        Access.Snapshot snapshot = search == null || search.isBlank() ? access.read(sight) : access.find(search.trim(), sight);
        List<Person> people = new ArrayList<>();
        for (UserModel user : snapshot.users().values()) {
            people.add(new Person(user.getId(), user.getUsername(), caller.is(user), canManage(caller, user)));
        }
        Data data = new Data(realm.getName(), people, snapshot.links(), Time.currentTime(),
                realm.getAccessTokenLifespan(), snapshot.cut());
        return json(data);
    }

    @POST
    @Path("disconnect")
    @Consumes(MediaType.APPLICATION_JSON)
    @Produces(MediaType.APPLICATION_JSON)
    public Response disconnect(Order order) {
        Caller caller = caller();
        UserModel user = person(order);
        requireManage(caller, user);
        Access.Result result;
        if (order.client() == null) {
            result = access.endEverywhere(user, false);
        } else {
            result = access.endForApp(user, app(caller, order.client()));
        }
        record(caller, user, "disconnect", order.client());
        return ended(result);
    }

    @POST
    @Path("block")
    @Consumes(MediaType.APPLICATION_JSON)
    @Produces(MediaType.APPLICATION_JSON)
    public Response block(Order order) {
        Caller caller = caller();
        UserModel user = person(order);
        requireManage(caller, user);
        if (caller.is(user)) {
            throw new BadRequestException();
        }
        Access.Result result = access.endEverywhere(user, true);
        record(caller, user, "block", null);
        return ended(result);
    }

    /** Only tokens issued to this page count, and only with Keycloak's own view rights. */
    private Caller caller() {
        AuthenticationManager.AuthResult result = new AppAuthManager.BearerTokenAuthenticator(session).authenticate();
        if (result == null) {
            throw new NotAuthorizedException("Bearer");
        }
        if (!PAGE_CLIENT.equals(result.token().getIssuedFor())) {
            throw new ForbiddenException();
        }
        AdminAuth auth = new AdminAuth(realm, result.token(), result.user(), result.client());
        AdminPermissionEvaluator can = AdminPermissions.evaluator(session, realm, auth);
        can.users().requireView();
        can.clients().requireView();
        return new Caller(auth, can);
    }

    private void requireManage(Caller caller, UserModel user) {
        if (!canManage(caller, user)) {
            LOG.warnf("Refused: user %s tried to end the access of user %s in realm %s",
                    caller.auth().getUser().getId(), user.getId(), realm.getName());
            throw new ForbiddenException();
        }
    }

    /** Stricter than Keycloak itself: nobody can end the access of a person who has more admin rights. */
    private boolean canManage(Caller caller, UserModel user) {
        return caller.can().users().canView(user) && caller.can().users().canManage(user)
                && !hasMoreAdminRights(user, caller.auth().getUser());
    }

    private boolean hasMoreAdminRights(UserModel user, UserModel than) {
        return Stream.of(realm.getClientByClientId(Constants.REALM_MANAGEMENT_CLIENT_ID), realm.getMasterAdminClient())
                .filter(client -> client != null && realm.equals(client.getRealm()))
                .flatMap(ClientModel::getRolesStream)
                .anyMatch(role -> user.hasRole(role) && !than.hasRole(role));
    }

    private UserModel person(Order order) {
        UserModel user = order == null || order.user() == null ? null : session.users().getUserById(realm, order.user());
        if (user == null) {
            throw new NotFoundException();
        }
        return user;
    }

    private ClientModel app(Caller caller, String id) {
        ClientModel client = realm.getClientById(id);
        if (client == null) {
            throw new NotFoundException();
        }
        caller.can().clients().requireView(client);
        return client;
    }

    private void record(Caller caller, UserModel user, String action, String client) {
        new AdminEventBuilder(realm, caller.auth(), session, session.getContext().getConnection())
                .operation(OperationType.ACTION)
                .resource("LIVE_ACCESS")
                .resourcePath("users", user.getId(), action)
                .detail("client", client == null ? "all" : client)
                .representation(new Detail(action, client == null ? "all" : client))
                .success();
    }

    private static Response ended(Access.Result result) {
        return json(result.untold() ? new EndedUntold(result.ended(), true) : new Ended(result.ended()));
    }

    private static Response json(Object body) {
        return Response.ok(body).header("Cache-Control", "no-store").build();
    }

    private Response file(String name, String type) {
        InputStream content = getClass().getResourceAsStream("/web/" + name);
        return Response.ok(content, type)
                .header("Cache-Control", "no-store")
                .header("X-Content-Type-Options", "nosniff")
                .header("Referrer-Policy", "no-referrer")
                .header("Content-Security-Policy", CONTENT_SECURITY_POLICY)
                .build();
    }
}

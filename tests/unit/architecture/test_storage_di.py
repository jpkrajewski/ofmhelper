# Copyright (C) 2026 jpkrajewski

import ast

from test_architecture import check, trees

STORAGE = "ofmhelpers.features.storage"
PROVIDERS = (
    "ofmhelpers.integrations.storage.gdrive",
    "ofmhelpers.integrations.storage.dropbox",
)
CONNECT_FLOWS = frozenset({"features/storage/dropbox_connect.py"})
FACTORY = f"{STORAGE}.client"
BUILDER = "features/storage/client.py"
COMPOSITION_ROOTS = frozenset(
    {
        "web/dependencies.py",
        "features/storage/jobs.py",
        "features/trials/tasks.py",
        "features/trials/posted.py",
        "features/threads/tasks.py",
        "features/distribution/publish.py",
        "features/distribution/sweep.py",
        "features/clone_links/review.py",
    },
)
PUBLIC = frozenset(
    {
        "service",
        "jobs",
        "client",
        "constants",
        "schema",
        "models",
        "posting",
        "storage_choice",
        "dropbox_connect",
    },
)
SECRETLESS_ROOTS = frozenset({"features/trials/cleanup.py"})
SECRETLESS_FACTORY = frozenset({f"{FACTORY}.saved_storage"})
RAW_CLIENT = frozenset(
    {
        "StorageClient",
        "ReviewPlace",
        "ScopedDrive",
        "ReadOnlyDrive",
        "PerThreadDrive",
        "DriveSheet",
    },
)
RAW_CLIENT_OWNERS = ("features/storage/", "integrations/", "features/fakes.py")
CONSTRUCTOR = "__init__"
STORAGE_PREFIX = "StorageService"
SERVICE_SUFFIX = "Service"
SELF_NAMES = frozenset({"self", "cls"})
FACTORY_DECORATORS = frozenset({"classmethod", "staticmethod"})
MODEL_BASE = "BaseModel"
NOT_MOVED_YET = frozenset(
    {
        "features/trials/folder.py",
        "features/trials/tasks.py",
        "features/threads/service.py",
        "features/threads/tasks.py",
        "features/distribution/sources.py",
        "features/distribution/sweep.py",
        "features/distribution/publish.py",
        "features/clone/service.py",
        "features/repurpose/service.py",
        "web/routers/generation/clone.py",
        "features/clone_links/page.py",
        "features/clone_links/review.py",
        "features/accounts/removal.py",
    },
)
CONSTANTS_CLASS = "StorageConstants"
CONSTANTS_BUILDER = "features/storage/client.py"


def imported(tree: ast.Module) -> set[str]:
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            found.add(node.module)
            found |= {f"{node.module}.{alias.name}" for alias in node.names}
    return found


def storage_modules(tree: ast.Module) -> set[str]:
    prefix = f"{STORAGE}."
    return {
        name.removeprefix(prefix).split(".")[0]
        for name in imported(tree)
        if name.startswith(prefix)
    }


def builds_a_service(tree: ast.Module) -> bool:
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        name = func.id if isinstance(func, ast.Name) else ""
        if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
            name = func.attr
        if name.startswith("StorageService"):
            return True
    return False


def names_in(node: ast.AST) -> set[str]:
    return {
        part.id if isinstance(part, ast.Name) else part.attr
        for part in ast.walk(node)
        if isinstance(part, ast.Name | ast.Attribute)
    }


def constructors(tree: ast.Module) -> set[ast.AST]:
    return {
        method
        for node in ast.walk(tree)
        if isinstance(node, ast.ClassDef)
        for method in node.body
        if isinstance(method, ast.FunctionDef) and method.name == CONSTRUCTOR
    }


def functions_taking_storage(tree: ast.Module) -> set[str]:
    exempt = constructors(tree)
    return {
        node.name
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
        and node not in exempt
        for arg in [*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs]
        if arg.annotation is not None
        and any(n.startswith("StorageService") for n in names_in(arg.annotation))
    }


def called_name(call: ast.Call) -> str:
    func = call.func
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return ""


def is_service_name(name: str) -> bool:
    return name.startswith(STORAGE_PREFIX) or name.endswith(SERVICE_SUFFIX)


def names_storage(annotation: ast.expr | None) -> bool:
    if annotation is None:
        return False
    return any(name.startswith(STORAGE_PREFIX) for name in names_in(annotation))


def classes(tree: ast.Module) -> list[ast.ClassDef]:
    return [node for node in ast.walk(tree) if isinstance(node, ast.ClassDef)]


def base_names(cls: ast.ClassDef) -> set[str]:
    found: set[str] = set()
    for base in cls.bases:
        found |= names_in(base)
    return found


def injected(function: ast.FunctionDef) -> list[ast.arg]:
    args = function.args
    return [
        arg
        for arg in [*args.posonlyargs, *args.args, *args.kwonlyargs]
        if arg.arg not in SELF_NAMES
    ]


def takes_storage_parts(cls: ast.ClassDef) -> bool:
    for method in cls.body:
        if isinstance(method, ast.FunctionDef) and method.name == CONSTRUCTOR:
            for arg in injected(method):
                if names_storage(arg.annotation):
                    return True
    return False


def is_service_class(cls: ast.ClassDef) -> bool:
    return is_service_name(cls.name) or takes_storage_parts(cls)


def builds_or_unpacks_a_part(cls: ast.ClassDef, init: ast.FunctionDef) -> bool:
    checked = is_service_class(cls)
    part_names: set[str] = set()
    for arg in injected(init):
        part_names.add(arg.arg)
    for node in ast.walk(init):
        if isinstance(node, ast.Call) and is_service_name(called_name(node)):
            return True
        if (
            checked
            and isinstance(node, ast.Attribute)
            and isinstance(node.value, ast.Name)
            and node.value.id in part_names
        ):
            return True
    return False


def constructors_that_build_parts(tree: ast.Module) -> set[str]:
    found: set[str] = set()
    for cls in classes(tree):
        for method in cls.body:
            if (
                isinstance(method, ast.FunctionDef)
                and method.name == CONSTRUCTOR
                and builds_or_unpacks_a_part(cls, method)
            ):
                found.add(f"{cls.name}.{CONSTRUCTOR}")
    return found


def is_factory(method: ast.stmt) -> bool:
    if not isinstance(method, ast.FunctionDef | ast.AsyncFunctionDef):
        return False
    for decorator in method.decorator_list:
        if names_in(decorator) & FACTORY_DECORATORS:
            return True
    return False


def alternate_constructors(tree: ast.Module) -> set[str]:
    found: set[str] = set()
    for cls in classes(tree):
        if not is_service_class(cls):
            continue
        own = {"cls", cls.name}
        for method in cls.body:
            if not is_factory(method):
                continue
            for node in ast.walk(method):
                if isinstance(node, ast.Call) and called_name(node) in own:
                    found.add(f"{cls.name}.{method.name}")
    return found


def models_holding_storage(tree: ast.Module) -> set[str]:
    found: set[str] = set()
    for cls in classes(tree):
        if MODEL_BASE not in base_names(cls):
            continue
        for field in cls.body:
            if (
                isinstance(field, ast.AnnAssign)
                and isinstance(field.target, ast.Name)
                and names_storage(field.annotation)
            ):
                found.add(f"{cls.name}.{field.target.id}")
    return found


def builds_storage_constants(tree: ast.Module) -> bool:
    return any(
        isinstance(node, ast.Call) and CONSTANTS_CLASS in names_in(node.func)
        for node in ast.walk(tree)
    )


def raw_client_imports(tree: ast.Module) -> set[str]:
    return {
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom)
        for alias in node.names
        if alias.name in RAW_CLIENT
    }


def test_no_function_outside_storage_takes_storage():
    found = {
        f"{name}::{function}"
        for name, tree in trees().items()
        if not name.startswith("features/storage/") and name not in NOT_MOVED_YET
        for function in functions_taking_storage(tree)
    }
    check(found, set())


def test_nothing_outside_storage_holds_the_raw_client():
    found = {
        f"{name}::{imported_name}"
        for name, tree in trees().items()
        if not name.startswith(RAW_CLIENT_OWNERS) and name not in NOT_MOVED_YET
        for imported_name in raw_client_imports(tree)
    }
    check(found, set())


def test_files_not_moved_yet_still_need_the_move():
    trees_now = trees()
    done = {
        name
        for name in NOT_MOVED_YET
        if not functions_taking_storage(trees_now[name])
        and not raw_client_imports(trees_now[name])
    }
    check(done, set())


def test_only_the_factory_builds_storage_constants():
    found = {
        name
        for name, tree in trees().items()
        if name != CONSTANTS_BUILDER and builds_storage_constants(tree)
    }
    check(found, set())


def test_only_the_factory_imports_a_storage_provider():
    found = {
        name
        for name, tree in trees().items()
        if not name.startswith("integrations/")
        and name != "features/storage/client.py"
        and name not in CONNECT_FLOWS
        and any(m.startswith(PROVIDERS) for m in imported(tree))
    }
    check(found, set())


def test_only_composition_roots_import_the_storage_factory():
    found = {
        name
        for name, tree in trees().items()
        if name not in COMPOSITION_ROOTS
        and any(m == FACTORY or m.startswith(f"{FACTORY}.") for m in imported(tree))
    }
    check(found, set())


def test_preview_worker_jobs_take_only_the_storage_that_reads_no_secret():
    found = {
        f"{name}::{module}"
        for name, tree in trees().items()
        if name in SECRETLESS_ROOTS
        for module in imported(tree)
        if module.startswith(f"{FACTORY}.") and module not in SECRETLESS_FACTORY
    }
    check(found, set())


def test_only_the_factory_builds_a_storage_service():
    found = {
        name
        for name, tree in trees().items()
        if name != BUILDER and builds_a_service(tree)
    }
    check(found, set())


def test_no_constructor_builds_a_part_or_unpacks_an_injected_one():
    found: set[str] = set()
    for name, tree in trees().items():
        for constructor in constructors_that_build_parts(tree):
            found.add(f"{name}::{constructor}")
    check(found, set())


def test_no_service_class_has_an_alternate_constructor():
    found: set[str] = set()
    for name, tree in trees().items():
        for method in alternate_constructors(tree):
            found.add(f"{name}::{method}")
    check(found, set())


def test_no_model_holds_a_storage_service():
    found: set[str] = set()
    for name, tree in trees().items():
        for field in models_holding_storage(tree):
            found.add(f"{name}::{field}")
    check(found, set())


def test_the_constructor_rules_see_what_they_look_for():
    unpacks = ast.parse(
        "class StorageService:\n"
        "    def __init__(self, *, uploads: StorageServiceUploads) -> None:\n"
        "        self.constants = uploads.constants\n"
        "class DownloadService:\n"
        "    def __init__(self, *, media: LinkDownloads) -> None:\n"
        "        self.again = media.again\n"
        "class Feature:\n"
        "    def __init__(self, *, media: LinkDownloads) -> None:\n"
        "        self.again = media.again\n"
        "class Builds:\n"
        "    def __init__(self, *, owner_id: int) -> None:\n"
        "        self.folders = StorageServiceFolders(owner_id=owner_id)\n"
        "class Model(BaseModel):\n"
        "    def __init__(self, *, sheet: StorageServiceSheet) -> None:\n"
        "        self.root = sheet.folders\n"
        "class Clean:\n"
        "    def __init__(self, *, folders: StorageServiceFolders) -> None:\n"
        "        self.folders = folders\n"
        "class Settings(BaseModel):\n"
        "    def __init__(self, *, source: Source) -> None:\n"
        "        self.name = source.name\n",
    )
    assert constructors_that_build_parts(unpacks) == {
        "StorageService.__init__",
        "DownloadService.__init__",
        "Builds.__init__",
        "Model.__init__",
    }


def test_the_alternate_constructor_rule_sees_what_it_looks_for():
    factories = ast.parse(
        "class StorageService:\n"
        "    @classmethod\n"
        "    def compose(cls, access):\n"
        "        return cls(uploads=access)\n"
        "class Feature:\n"
        "    def __init__(self, *, folders: StorageServiceFolders) -> None:\n"
        "        self.folders = folders\n"
        "    @staticmethod\n"
        "    def make():\n"
        "        return Feature(folders=None)\n"
        "class DownloadService(Base):\n"
        "    @classmethod\n"
        "    def of(cls, actor: str) -> DownloadService:\n"
        "        part = cls(actor=actor)\n"
        "        return part\n"
        "class Point(BaseModel):\n"
        "    @classmethod\n"
        "    def of(cls, x: int) -> Point:\n"
        "        return cls(x=x)\n"
        "class Plain:\n"
        "    @classmethod\n"
        "    def name(cls) -> str:\n"
        "        return str(cls)\n"
        "class Client:\n"
        "    @classmethod\n"
        "    def from_env(cls, key: str) -> Client:\n"
        "        return cls(key)\n",
    )
    assert alternate_constructors(factories) == {
        "StorageService.compose",
        "Feature.make",
        "DownloadService.of",
    }


def test_the_model_field_rule_sees_what_it_looks_for():
    models = ast.parse(
        "class Part(BaseModel):\n"
        "    storage: StorageService\n"
        "    sheet: service.StorageServiceSheet | None = None\n"
        "    name: str\n"
        "class Frozen(pydantic.BaseModel):\n"
        "    model_config = ConfigDict(frozen=True)\n"
        "    folders: list[StorageServiceFolders]\n"
        "class Plain:\n"
        "    storage: StorageService\n",
    )
    assert models_holding_storage(models) == {
        "Part.storage",
        "Part.sheet",
        "Frozen.folders",
    }


def test_other_code_reaches_storage_only_through_its_public_modules():
    found = {
        f"{name}::{module}"
        for name, tree in trees().items()
        if not name.startswith("features/storage/")
        for module in storage_modules(tree) - PUBLIC
    }
    check(found, set())


def test_the_rules_see_what_they_look_for():
    tree = ast.parse(
        "from ofmhelpers.features.storage import folders\n"
        "from ofmhelpers.features.storage.review import StorageServiceReview\n"
        "from ofmhelpers.integrations.storage.gdrive import connect\n"
        "StorageServiceReview(client=None)\n",
    )

    assert storage_modules(tree) == {"folders", "review"}
    assert builds_a_service(tree)
    assert any(m.startswith(PROVIDERS) for m in imported(tree))
    assert not builds_a_service(ast.parse("storage_from(access)\n"))
    taking = ast.parse(
        "from ofmhelpers.integrations.storage import DriveSheet\n"
        "def read(folders: StorageServiceFolders | None, day: date) -> None: ...\n"
        "def page(*, uploads: service.StorageServiceUploads) -> None: ...\n"
        "def route(storage: Storage) -> None: ...\n"
        "class Part(BaseModel):\n"
        "    storage: StorageService\n"
        "    @classmethod\n"
        "    def compose(cls, storage: StorageService) -> Part: ...\n"
        "class Feature:\n"
        "    def __init__(self, *, folders: StorageServiceFolders) -> None: ...\n"
        "    def run(self, storage: StorageService) -> None: ...\n"
        "def __init__(storage: StorageService) -> None: ...\n",
    )
    assert functions_taking_storage(taking) == {
        "read",
        "page",
        "compose",
        "run",
        "__init__",
    }
    assert raw_client_imports(taking) == {"DriveSheet"}
    assert builds_storage_constants(ast.parse("c = StorageConstants()\n"))
    assert builds_storage_constants(ast.parse("c = constants.StorageConstants()\n"))
    assert builds_storage_constants(
        ast.parse("c = StorageConstants.model_validate({})\n"),
    )
    assert not builds_storage_constants(ast.parse("c = self.constants\n"))
    assert not builds_storage_constants(
        ast.parse("from m import StorageConstants\nx: StorageConstants\n"),
    )

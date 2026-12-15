locals {
  tags = {
    project = var.name
    purpose = "agentic-data-platform-tutorial"
    managed = "terraform"
  }

  # infra/versions.env pins versions for local Docker and this VM alike.
  versions = {
    for line in split("\n", file("${path.module}/../../../versions.env")) :
    split("=", trimspace(line))[0] => join("=", slice(split("=", trimspace(line)), 1, length(split("=", trimspace(line)))))
    if length(regexall("^[A-Z_]+=", trimspace(line))) > 0
  }
}

# Control plane (OpenMetadata) + orchestration plane (Prefect) on one VM.
module "platform_host" {
  source = "../../modules/platform-host-aws"

  name          = var.name
  instance_type = var.instance_type
  allowed_cidrs = var.allowed_cidrs
  vpc_id        = var.vpc_id
  subnet_id     = var.subnet_id

  openmetadata_compose_ref = local.versions["OPENMETADATA_COMPOSE_REF"]
  prefect_image            = local.versions["PREFECT_IMAGE"]
  postgres_image           = local.versions["POSTGRES_IMAGE"]
  prefect_compose          = file("${path.module}/../../../local/docker-compose.prefect.yml")
  semantic_graph_compose   = var.enable_semantic_graph ? file("${path.module}/../../../local/docker-compose.semantic-graph.yml") : null
  fuseki_image             = var.enable_semantic_graph ? local.versions["FUSEKI_IMAGE"] : null
  tags                     = local.tags
}

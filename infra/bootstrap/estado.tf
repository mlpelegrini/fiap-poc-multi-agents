# Bucket do estado do Terraform: um só para a conta, uma chave por pilha (bootstrap/, staging/, prod/).
# Lock nativo do S3 (use_lockfile) no lugar da tabela do DynamoDB, que o Terraform marcou como obsoleta.
resource "aws_s3_bucket" "estado" {
  bucket = "quantum-tfstate-${data.aws_caller_identity.atual.account_id}"

  lifecycle {
    prevent_destroy = true
  }
}

resource "aws_s3_bucket_versioning" "estado" {
  bucket = aws_s3_bucket.estado.id
  versioning_configuration {
    status = "Enabled" # recuperar um estado corrompido = restaurar a versão anterior
  }
}

# Exceção AWS-0132 (CMK) registrada em docs/seguranca/excecoes.md.
#trivy:ignore:AWS-0132
resource "aws_s3_bucket_server_side_encryption_configuration" "estado" {
  bucket = aws_s3_bucket.estado.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256" # SSE-S3: sem custo de KMS; o acesso é controlado pela política abaixo
    }
  }
}

resource "aws_s3_bucket_public_access_block" "estado" {
  bucket                  = aws_s3_bucket.estado.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_ownership_controls" "estado" {
  bucket = aws_s3_bucket.estado.id
  rule {
    object_ownership = "BucketOwnerEnforced"
  }
}

resource "aws_s3_bucket_lifecycle_configuration" "estado" {
  bucket = aws_s3_bucket.estado.id
  rule {
    id     = "versoes-antigas"
    status = "Enabled"
    filter {}
    noncurrent_version_expiration {
      noncurrent_days = 90
    }
    abort_incomplete_multipart_upload {
      days_after_initiation = 7
    }
  }
}

# Política do bucket: só TLS; cada role de ambiente lê e grava só a própria chave e não altera o bucket.
# As roles têm PowerUserAccess (s3:* em tudo), então os limites ficam aqui, como negação explícita.
data "aws_iam_policy_document" "estado" {
  statement {
    sid     = "SomenteTLS"
    effect  = "Deny"
    actions = ["s3:*"]
    resources = [
      aws_s3_bucket.estado.arn,
      "${aws_s3_bucket.estado.arn}/*",
    ]
    principals {
      type        = "*"
      identifiers = ["*"]
    }
    condition {
      test     = "Bool"
      variable = "aws:SecureTransport"
      values   = ["false"]
    }
  }

  statement {
    sid    = "EsteiraNaoAlteraOBucket"
    effect = "Deny"
    actions = [
      "s3:DeleteBucket",
      "s3:PutBucketPolicy",
      "s3:DeleteBucketPolicy",
      "s3:PutBucketVersioning",
      "s3:PutLifecycleConfiguration",
      "s3:PutEncryptionConfiguration",
      "s3:PutBucketPublicAccessBlock",
      "s3:PutBucketOwnershipControls",
      "s3:DeleteObjectVersion",
    ]
    resources = [
      aws_s3_bucket.estado.arn,
      "${aws_s3_bucket.estado.arn}/*",
    ]
    principals {
      type        = "AWS"
      identifiers = [for r in aws_iam_role.esteira : r.arn]
    }
  }

  dynamic "statement" {
    for_each = var.ambientes
    content {
      sid     = "SoAPropriaChave${title(statement.value)}"
      effect  = "Deny"
      actions = ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"]
      principals {
        type        = "AWS"
        identifiers = [aws_iam_role.esteira[statement.value].arn]
      }
      not_resources = ["${aws_s3_bucket.estado.arn}/${statement.value}/*"]
    }
  }
}

resource "aws_s3_bucket_policy" "estado" {
  bucket = aws_s3_bucket.estado.id
  policy = data.aws_iam_policy_document.estado.json

  depends_on = [aws_s3_bucket_public_access_block.estado]
}

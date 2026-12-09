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

# Política do bucket: só TLS. As roles da esteira só têm, na própria política, ListBucket no bucket e
# Get/Put/DeleteObject em <amb>/* (politicas_esteira.tf): não leem o estado do outro ambiente nem alteram o bucket.
# A negação lista as actions por extenso (regra de 09/12/2026: nenhuma action com curinga).
data "aws_iam_policy_document" "estado" {
  statement {
    sid    = "SomenteTLS"
    effect = "Deny"
    actions = [
      "s3:GetObject", "s3:PutObject", "s3:DeleteObject", "s3:GetObjectVersion", "s3:DeleteObjectVersion",
      "s3:ListBucket", "s3:ListBucketVersions", "s3:GetBucketPolicy", "s3:PutBucketPolicy",
      "s3:DeleteBucketPolicy", "s3:DeleteBucket",
    ]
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
}

resource "aws_s3_bucket_policy" "estado" {
  bucket = aws_s3_bucket.estado.id
  policy = data.aws_iam_policy_document.estado.json

  depends_on = [aws_s3_bucket_public_access_block.estado]
}

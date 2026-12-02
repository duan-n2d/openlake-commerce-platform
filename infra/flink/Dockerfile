FROM flink:1.20.0-scala_2.12-java17

USER root
RUN apt-get update \
    && apt-get install -y --no-install-recommends python3 python3-pip curl ca-certificates \
    && ln -s /usr/bin/python3 /usr/bin/python \
    && rm -rf /var/lib/apt/lists/*

RUN --mount=type=cache,target=/root/.cache/pip \
    python3 -m pip install --retries 10 --timeout 120 apache-flink==1.20.0

# Runtime bundles belong on the SQL classpath, not in a plugin subdirectory.
RUN curl --fail --location --retry 3 -o /opt/flink/lib/flink-sql-connector-kafka-3.3.0-1.20.jar \
      https://repo.maven.apache.org/maven2/org/apache/flink/flink-sql-connector-kafka/3.3.0-1.20/flink-sql-connector-kafka-3.3.0-1.20.jar \
    && curl --fail --location --retry 3 -o /opt/flink/lib/iceberg-flink-runtime-1.20-1.8.1.jar \
      https://repo.maven.apache.org/maven2/org/apache/iceberg/iceberg-flink-runtime-1.20/1.8.1/iceberg-flink-runtime-1.20-1.8.1.jar \
    && curl --fail --location --retry 3 -o /opt/flink/lib/iceberg-aws-bundle-1.8.1.jar \
      https://repo.maven.apache.org/maven2/org/apache/iceberg/iceberg-aws-bundle/1.8.1/iceberg-aws-bundle-1.8.1.jar \
    && curl --fail --location --retry 3 -o /opt/flink/lib/hadoop-client-api-3.3.6.jar \
      https://repo.maven.apache.org/maven2/org/apache/hadoop/hadoop-client-api/3.3.6/hadoop-client-api-3.3.6.jar \
    && curl --fail --location --retry 3 -o /opt/flink/lib/hadoop-client-runtime-3.3.6.jar \
      https://repo.maven.apache.org/maven2/org/apache/hadoop/hadoop-client-runtime/3.3.6/hadoop-client-runtime-3.3.6.jar

RUN mkdir -p /opt/flink/checkpoints && chown -R flink:flink /opt/flink/checkpoints
USER flink

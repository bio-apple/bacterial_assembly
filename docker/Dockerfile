FROM alpine:latest
RUN apk add --no-cache bash && mkdir -p /lib64/ /ref/ /script/ /raw_data/ /outdir/ && \
    wget -q -O /etc/apk/keys/sgerrand.rsa.pub https://alpine-pkgs.sgerrand.com/sgerrand.rsa.pub && \
    wget https://github.com/sgerrand/alpine-pkg-glibc/releases/download/2.35-r1/glibc-2.35-r1.apk &&  \
    apk add --no-cache --force-overwrite glibc-2.35-r1.apk && rm glibc-2.35-r1.apk && ln -s /usr/glibc-compat/lib/* /lib64/ && \
    wget -q -O /opt/Miniforge3-Linux-x86_64.sh https://github.com/conda-forge/miniforge/releases/latest/download/Miniforge3-Linux-x86_64.sh && \
    bash /opt/Miniforge3-Linux-x86_64.sh -f -b -p /opt/conda/ && rm -rf /opt/Miniforge3-Linux-x86_64.sh /var/cache/apk/* &&  \
    /opt/conda/bin/pip3 install quast && \
    /opt/conda/bin/conda install bioconda::fastp bioconda::shovill bioconda::megahit conda-forge::matplotlib &&  \
    /opt/conda/bin/mamba create --name validatefastq --channel bioconda biopet-validatefastq && \
    /opt/conda/bin/mamba create --name spades --channel conda-forge --channel bioconda --channel defaults spades && \
    /opt/conda/bin/mamba create --name unicycler --channel conda-forge --channel bioconda --channel defaults unicycler && \
    /opt/conda/bin/mamba install -n spades -y -c conda-forge libgomp && \
    /opt/conda/bin/mamba install -n unicycler -y -c conda-forge libgomp && \
    ln -sfn libgomp.so.1.0.0 /opt/conda/envs/spades/lib/libgomp.so.1 && \
    ln -sfn libgomp.so.1.0.0 /opt/conda/envs/unicycler/lib/libgomp.so.1 && \
    /opt/conda/bin/mamba install -y -c bioconda -c conda-forge skesa && \
    /opt/conda/bin/conda clean -a -y

ENV LD_LIBRARY_PATH="/lib:/lib64:${LD_LIBRARY_PATH:-}"